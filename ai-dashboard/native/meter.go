package main

import (
	"time"

	prices "github.com/pydantic/genai-prices/packages/go"
)

// Raw counters are cumulative snapshots. Presence, including a reported zero,
// must survive decoding. None of the fields come from an estimated token count.
type meter map[string]int64

func (u meter) read(f string, m object) error {
	if b := asMap(m["message"]); b != nil {
		m = b
	}
	if b := asMap(m["response"]); b != nil {
		m = b
	}
	usage := asMap(m["usage"])
	in, out := "input_tokens", "output_tokens"
	if f == "chat" {
		in, out = "prompt_tokens", "completion_tokens"
	}
	if f == "gemini" {
		in, out = "promptTokenCount", "candidatesTokenCount"
		usage = asMap(m["usageMetadata"])
	}
	var bad bool
	take := func(src object, k, to string) {
		v, ok := src[k]
		if !ok {
			return
		}
		n, ok := v.(float64)
		if !ok || n < 0 || n > 1<<40 || n != float64(int64(n)) || int64(n) < u[to] {
			bad = true
			return
		}
		u[to] = int64(n)
	}
	take(usage, in, "input")
	take(usage, out, "output")
	if f == "gemini" {
		take(usage, "cachedContentTokenCount", "cacheRead")
		take(usage, "thoughtsTokenCount", "reasoning")
		take(usage, "totalTokenCount", "total")
	} else if f == "messages" {
		take(usage, "cache_read_input_tokens", "cacheRead")
		take(usage, "cache_creation_input_tokens", "cacheWrite")
	} else {
		take(asMap(usage[in+"_details"]), "cached_tokens", "cacheRead")
		take(asMap(usage[out+"_details"]), "reasoning_tokens", "reasoning")
		take(usage, "total_tokens", "total")
	}
	if bad {
		return incomplete
	}
	return nil
}

// observed retains only provider-supplied counters. In particular, a
// disconnected stream must not turn missing input or output into zero.
func (u meter) observed(f string) meter {
	v := meter{}
	for k, n := range u {
		if k != "total" {
			v[k] = n
		}
	}
	if _, ok := v["input"]; ok && f == "messages" {
		v["input"] += v["cacheRead"] + v["cacheWrite"]
	}
	if _, ok := v["output"]; ok && f == "gemini" {
		v["output"] += v["reasoning"]
	}
	return v
}

func (u meter) normalized(f string) (meter, error) {
	v := u.observed(f)
	_, a := u["input"]
	_, b := u["output"]
	if !a || !b {
		return v, incomplete
	}
	total := v["input"] + v["output"]
	if n, ok := u["total"]; ok && n != total {
		return v, incomplete
	}
	if v["input"] < v["cacheRead"]+v["cacheWrite"] || v["output"] < v["reasoning"] {
		return v, incomplete
	}
	v["total"] = total
	return v, nil
}

// Produce the client's own accounting dialect from verified provider data.
// Do not forward RelayKit's internal billing structures to downstream clients.
func (u meter) wire(f string) object {
	m := object{}
	put := func(k, key string) {
		if n, ok := u[k]; ok {
			m[key] = n
		}
	}
	switch f {
	case "messages":
		m["input_tokens"] = u["input"] - u["cacheRead"] - u["cacheWrite"]
		m["output_tokens"] = u["output"]
		put("cacheRead", "cache_read_input_tokens")
		put("cacheWrite", "cache_creation_input_tokens")
	case "gemini":
		m["promptTokenCount"] = u["input"]
		m["candidatesTokenCount"] = u["output"] - u["reasoning"]
		m["totalTokenCount"] = u["total"]
		put("cacheRead", "cachedContentTokenCount")
		put("reasoning", "thoughtsTokenCount")
	default:
		in, out := "input_tokens", "output_tokens"
		if f == "chat" {
			in, out = "prompt_tokens", "completion_tokens"
		}
		m[in], m[out], m["total_tokens"] = u["input"], u["output"], u["total"]
		if n, ok := u["cacheRead"]; ok {
			m[in+"_details"] = object{"cached_tokens": n}
		}
		if n, ok := u["reasoning"]; ok {
			m[out+"_details"] = object{"reasoning_tokens": n}
		}
	}
	return m
}

var calculator *prices.Calculator
var priceVersion = "v0.4.1"

func (u meter) cost(target, model, tier string, at time.Time) *float64 {
	if tier != "" && tier != "default" {
		return nil
	}
	provider := map[string]string{"chat": "openai", "responses": "openai", "messages": "anthropic", "xai": "x-ai", "gemini": "google"}[target]
	usage := prices.Usage{prices.UsageInputTokens: float64(u["input"]), prices.UsageOutputTokens: float64(u["output"])}
	for k, key := range map[string]prices.UsageKey{"cacheRead": prices.UsageCacheReadTokens, "cacheWrite": prices.UsageCacheWriteTokens, "reasoning": prices.UsageOutputReasoningTokens} {
		if n, ok := u[k]; ok {
			usage[key] = float64(n)
		}
	}
	req := prices.PriceRequest{ProviderID: provider, Model: model, Timestamp: at, Usage: usage}
	calc := prices.Calculate
	if calculator != nil {
		calc = calculator.Calculate
	}
	p, err := calc(req)
	if err != nil || len(p.Warnings) != 0 || p.ProviderID != provider || p.TotalPrice < 0 {
		return nil
	}
	return &p.TotalPrice
}
