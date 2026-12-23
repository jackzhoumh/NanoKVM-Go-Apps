package main

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"math"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"time"
)

// Only read-only fixed operations are available on the local report endpoint.
// Caller-provided project labels are never interpolated into hosts.
type lookup struct {
	Target, Proof, Project, Model, Kind, Period string
	QueryProject, Table, Location, ServiceID    string
	MaxBytes                                    int64
}

func (q lookup) query(ctx context.Context, day, end time.Time, page string) (*http.Request, error) {
	host := hosts[q.Target]
	if host == "" || q.Proof == "" || len(q.Proof) > 4096 || len(page) > 512 ||
		q.Project != "" && !modelName.MatchString(q.Project) {
		return nil, invalid
	}
	method, path := "GET", "/v1/models"
	args := url.Values{}
	var body []byte
	if q.Kind == "model" {
		if !modelName.MatchString(q.Model) {
			return nil, invalid
		}
		if q.Target == "gemini" {
			path = "/v1beta/models"
		}
		path += "/" + q.Model
	} else if q.Kind == "invoices" && q.Target == "xai" && q.Project != "" && page == "" {
		host = "management-api.x.ai"
		path = "/v1/billing/teams/" + q.Project + "/invoices"
		cycle := previousMonth(end)
		args.Set("billingCycle.year", strconv.Itoa(cycle.Year()))
		args.Set("billingCycle.month", strconv.Itoa(int(cycle.Month())))
	} else if q.Kind == "balance" && q.Target == "xai" && q.Project != "" && page == "" {
		host = "management-api.x.ai"
		path = "/v1/billing/teams/" + q.Project + "/prepaid/balance"
	} else if q.Kind == "usage" || q.Kind == "cost" {
		if page != "" {
			args.Set("page", page)
		}
		switch q.Target {
		case "responses", "chat":
			path = "/v1/organization/usage/completions"
			if q.Kind == "cost" {
				path = "/v1/organization/costs"
			}
			args.Set("start_time", strconv.FormatInt(day.Unix(), 10))
			args.Set("end_time", strconv.FormatInt(end.Unix(), 10))
			if q.Project != "" {
				args.Set("project_ids", q.Project)
			}
		case "messages":
			path = "/v1/organizations/analytics/" + q.Kind
			args.Set("starting_at", day.Format(time.RFC3339))
			args.Set("ending_at", end.Format(time.RFC3339))
			// A daily bucket rounds both ends down to midnight, dropping
			// the current day. Without it analytics aggregates whole hours.
			if q.Project != "" {
				args.Set("workspace_ids[]", q.Project)
			}
		case "xai":
			if q.Project == "" || q.Kind != "usage" || page != "" {
				return nil, invalid
			}
			host = "management-api.x.ai"
			method = "POST"
			path = "/v1/billing/teams/" + q.Project + "/usage"
			body, _ = json.Marshal(object{"analyticsRequest": object{
				"timeRange": object{"startTime": day.Format(time.DateTime), "endTime": end.Format(time.DateTime), "timezone": "Etc/GMT"},
				"timeUnit":  "TIME_UNIT_DAY", "values": []object{{"name": "units", "aggregation": "AGGREGATION_SUM"}},
				"groupBy": []string{"unit_type", "unit_price"}, "filters": []string{},
			}})
		default:
			return nil, invalid
		}
	} else {
		return nil, invalid
	}
	endpoint := url.URL{Scheme: "https", Host: host, Path: path, RawQuery: args.Encode()}
	req, err := http.NewRequestWithContext(ctx, method, endpoint.String(), bytes.NewReader(body))
	if err != nil {
		return nil, err
	}
	authorize(req, q.Target, q.Proof)
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	if q.Target == "messages" && q.Kind != "model" {
		req.Header.Set("anthropic-version", "2026-10-21")
		req.Header.Set("anthropic-beta", "analytics-usage-cost-2026-08-24")
	}
	return req, nil
}

// readReport never forwards a provider's raw error body or credentials.
func readReport(req *http.Request, limit int64) (object, object) {
	failure := object{"status": 502}
	r, err := client.Do(req)
	if err != nil {
		return nil, failure
	}
	defer r.Body.Close()
	if r.StatusCode != 200 {
		if r.StatusCode >= 400 && r.StatusCode <= 599 {
			failure["status"] = r.StatusCode
		}
		if n := retrySeconds(r.Header); n > 0 {
			failure["retryAfter"] = n
		}
		return nil, failure
	}
	data, err := io.ReadAll(io.LimitReader(r.Body, limit+1))
	var doc object
	if err != nil || int64(len(data)) > limit || json.Unmarshal(data, &doc) != nil || doc == nil {
		return nil, failure
	}
	return doc, nil
}

func (q lookup) report(ctx context.Context) object {
	return q.reportAt(ctx, time.Now())
}

func (q lookup) reportAt(ctx context.Context, now time.Time) object {
	now = now.UTC().Truncate(time.Second)
	day := now.Truncate(24 * time.Hour)
	switch q.Period {
	case "", "day":
	case "week":
		day = day.AddDate(0, 0, -(int(day.Weekday())+6)%7)
	case "month":
		day = day.AddDate(0, 0, 1-day.Day())
	default:
		return object{"status": 422}
	}
	if q.Kind == "export" {
		return q.exportReport(ctx, day, now)
	}
	if q.Table != "" || q.QueryProject != "" || q.ServiceID != "" || q.Location != "" || q.MaxBytes != 0 {
		return object{"status": 422}
	}
	if q.Target == "messages" && (q.Kind == "usage" || q.Kind == "cost") {
		now = now.Truncate(time.Hour)
		if !day.Before(now) {
			return object{"status": 204}
		}
	}
	reply := object{"status": 502}
	var rows []any
	page := ""
	seen := map[string]bool{}
	var refreshed int64
	for i := 0; i < 8; i++ {
		req, err := q.query(ctx, day, now, page)
		if err != nil {
			return object{"status": 422}
		}
		doc, failure := readReport(req, 1<<20)
		if failure != nil {
			return failure
		}
		if doc["limitReached"] == true || doc["error"] != nil {
			return reply
		}
		if q.Kind == "model" {
			match := str(doc["id"]) == q.Model || strings.TrimPrefix(str(doc["name"]), "models/") == q.Model
			if !match {
				return reply
			}
			return object{"status": 200, "available": true}
		}
		if q.Kind == "invoices" {
			return invoiceTotals(q.Project, previousMonth(now), doc)
		}
		if q.Kind == "balance" {
			for _, v := range array(doc["changes"]) {
				if asMap(v)["teamId"] != q.Project {
					return reply
				}
			}
			cents, err := strconv.ParseInt(str(asMap(doc["total"])["val"]), 10, 53)
			if err != nil {
				return reply
			}
			return object{"status": 200, "balanceCents": cents}
		}
		field := "data"
		if q.Target == "xai" {
			field = "timeSeries"
		}
		list, ok := doc[field].([]any)
		if !ok {
			return reply
		}
		if q.Target == "messages" && doc["data_refreshed_at"] != nil {
			stamp, err := time.Parse(time.RFC3339, str(doc["data_refreshed_at"]))
			if err != nil || stamp.Unix() <= 0 {
				return reply
			}
			if refreshed == 0 || refreshed > stamp.Unix() {
				refreshed = stamp.Unix()
			}
		}
		for _, value := range list {
			row := q.reportRow(asMap(value))
			if row == nil {
				return reply
			}
			rows = append(rows, row)
		}
		next := str(doc["next_page"])
		if (doc["next_page"] != nil && doc["next_page"] != next) ||
			(doc["has_more"] != nil && doc["has_more"] != (next != "")) {
			return reply
		}
		if next == "" {
			if len(rows) == 0 {
				return object{"status": 204}
			}
			result := object{"status": 200, "rows": rows, "start": day.Unix(), "end": now.Unix()}
			if refreshed != 0 {
				result["refreshed"] = refreshed
			}
			return result
		}
		if seen[next] || len(next) > 512 || q.Target == "xai" {
			return reply
		}
		seen[next] = true
		page = next
	}
	return reply
}

// Preserve the shapes consumed by the local aggregator, without returning
// dimensions such as project, workspace, user, invoice or credential IDs.
func (q lookup) reportRow(row object) object {
	switch q.Target {
	case "messages":
		if workspace := asMap(row["group"])["workspace_id"]; q.Project != "" && workspace != nil && workspace != q.Project {
			return nil
		}
		part := asMap(row[q.Kind])
		if q.Kind == "usage" {
			if !tokenCount(part["total_tokens"]) {
				return nil
			}
			return object{"usage": object{"total_tokens": part["total_tokens"]}}
		}
		if part["currency"] != "USD" || !amount(part["amount"]) {
			return nil
		}
		return object{"cost": object{"currency": "USD", "amount": part["amount"]}}
	case "xai":
		group := array(row["group"])
		if len(group) != 2 || str(group[0]) == "" || !amount(group[1]) {
			return nil
		}
		unit := "other"
		if strings.Contains(strings.ToLower(str(group[0])), "token") {
			unit = "tokens"
		}
		var points []any
		for _, point := range array(row["dataPoints"]) {
			values := array(asMap(point)["values"])
			if len(values) != 1 || !amount(values[0]) {
				return nil
			}
			points = append(points, object{"values": values})
		}
		if len(points) == 0 {
			return nil
		}
		return object{"group": []any{unit, group[1]}, "dataPoints": points}
	}
	items := array(row["results"])
	if items == nil {
		return nil
	}
	results := make([]any, 0, len(items))
	for _, entry := range items {
		data := asMap(entry)
		if project := data["project_id"]; q.Project != "" && project != nil && project != q.Project {
			return nil
		}
		if q.Kind == "usage" {
			if !tokenCount(data["input_tokens"]) || !tokenCount(data["output_tokens"]) {
				return nil
			}
			results = append(results, object{"input_tokens": data["input_tokens"], "output_tokens": data["output_tokens"]})
		} else {
			money := asMap(data["amount"])
			if !strings.EqualFold(str(money["currency"]), "USD") || !amount(money["value"]) {
				return nil
			}
			results = append(results, object{"amount": object{"currency": "usd", "value": money["value"]}})
		}
	}
	return object{"results": results}
}

func tokenCount(value any) bool {
	n, ok := value.(float64)
	return ok && n >= 0 && n < 1<<53 && math.Trunc(n) == n
}

func amount(value any) bool {
	n, ok := value.(float64)
	if !ok {
		var err error
		n, err = strconv.ParseFloat(str(value), 64)
		if err != nil {
			return false
		}
	}
	return n >= 0 && n < 1<<53
}

// windows preserves only documented numeric rate-limit fields. A refill time
// is never interpreted as proof of recovery or an account balance.
func windows(target string, h http.Header, now time.Time) []object {
	var out []object
	for _, unit := range []string{"requests", "tokens", "input-tokens", "output-tokens", "project-tokens", "project-requests"} {
		field := func(k string) string {
			switch target {
			case "chat", "responses":
				return h.Get("x-ratelimit-" + k + "-" + unit)
			case "messages":
				return h.Get("anthropic-ratelimit-" + unit + "-" + k)
			}
			return ""
		}
		remaining, err := strconv.ParseUint(field("remaining"), 10, 53)
		if err != nil {
			continue
		}
		row := object{"unit": unit, "remaining": remaining, "observed": now.Unix()}
		if n, err := strconv.ParseUint(field("limit"), 10, 53); err == nil && n >= remaining {
			row["limit"] = n
		}
		if target == "messages" {
			if stamp, err := time.Parse(time.RFC3339, field("reset")); err == nil {
				row["reset"] = stamp.Unix()
			}
		} else if d, err := time.ParseDuration(field("reset")); err == nil && d >= 0 {
			row["reset"] = now.Add(d).Unix()
		}
		out = append(out, row)
	}
	return out
}

func previousMonth(end time.Time) time.Time {
	return time.Date(end.Year(), end.Month(), 1, 0, 0, 0, 0, time.UTC).AddDate(0, -1, 0)
}

// Keep identifiers, line items, payment attempts and asset URLs inside the
// decoder. Only paid monthly invoices for the requested team are counted.
func invoiceTotals(team string, cycle time.Time, doc object) object {
	bad := object{"status": 502}
	rows := array(doc["invoices"])
	if rows == nil || doc["has_more"] == true || doc["limitReached"] == true || str(doc["next_page"]) != "" {
		return bad
	}
	seen := map[string]bool{}
	var paid int64
	count := 0
	for _, v := range rows {
		row := asMap(v)
		id := str(row["invoiceId"])
		if row["teamId"] != team || id == "" || seen[id] {
			return bad
		}
		seen[id] = true
		if row["monthly"] == nil {
			continue
		}
		period := asMap(asMap(row["monthly"])["billingCycle"])
		if period["year"] != float64(cycle.Year()) || period["month"] != float64(cycle.Month()) {
			return bad
		}
		if row["invoiceStatus"] != "PAID" {
			continue
		}
		total, err := strconv.ParseInt(str(row["total"]), 10, 53)
		if err != nil || total < 0 || paid > (1<<53)-1-total {
			return bad
		}
		paid += total
		count++
	}
	return object{"status": 200, "start": cycle.Unix(), "end": cycle.AddDate(0, 1, 0).Unix(), "paidCount": count, "paidCents": paid}
}
