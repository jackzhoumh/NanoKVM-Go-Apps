package main

import (
	"encoding/json"
	"io"
	"net/http"
	"strconv"
	"time"
)

// Keep a small allowlist of stable codes. Free-form error text never leaves
// the native process and the HTTP code alone is not proof of an empty balance.
func fault(target string, status int, reader io.Reader) string {
	var doc struct {
		Error struct {
			Code   any
			Type   string
			Status string
		}
	}
	raw, err := io.ReadAll(io.LimitReader(reader, 16385))
	if err == nil && len(raw) <= 16384 && json.Unmarshal(raw, &doc) == nil && (status == 402 || status == 429 || status == 400) {
		code := str(doc.Error.Code)
		if target == "responses" || target == "chat" {
			switch code {
			case "credit_balance_exhausted":
				return "exhausted"
			case "organization_spend_limit_exceeded", "project_spend_limit_exceeded", "api_key_spend_limit_exceeded", "organization_usage_limit_exceeded":
				return "spendLimit"
			case "insufficient_quota":
				return "billingUnknown"
			}
			if doc.Error.Type == "insufficient_quota" {
				return "billingUnknown"
			}
		}
		if target == "messages" && doc.Error.Type == "billing_error" {
			return "billingUnknown"
		}
	}
	switch status {
	case 401:
		return "credential"
	case 403:
		return "permission"
	case 402:
		return "billingUnknown"
	case 408, 504:
		return "timeout"
	case 429:
		return "limit"
	}
	if status >= 500 {
		return "upstream"
	}
	return "request"
}

func retrySeconds(h http.Header) int64 {
	v := h.Get("Retry-After")
	if n, e := strconv.ParseUint(v, 10, 32); e == nil {
		return int64(n)
	}
	if until, e := http.ParseTime(v); e == nil {
		return max(1, int64(time.Until(until).Seconds())+1)
	}
	return 0
}
