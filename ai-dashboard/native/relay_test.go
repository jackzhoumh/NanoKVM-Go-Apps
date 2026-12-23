package main

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"strings"
	"testing"
	"time"
)

func testJob() job {
	return job{Source: "gemini", Target: "messages", Model: "model", Stream: true, Proof: id(), Body: object{
		"contents": []any{object{"role": "user", "parts": []any{object{"text": "example"}}}},
	}}
}

func TestUpstreamIdleConnections(t *testing.T) {
	// A single provider can serve four inferences and three report readers.
	transport, ok := client.Transport.(*http.Transport)
	if !ok {
		t.Fatal("unexpected upstream transport")
	}
	if transport.MaxIdleConns != 10 || transport.MaxIdleConnsPerHost != 7 {
		t.Fatalf("idle limits: total %d, per host %d", transport.MaxIdleConns, transport.MaxIdleConnsPerHost)
	}
	if transport.IdleConnTimeout != 30*time.Second || transport.DisableKeepAlives {
		t.Fatal("upstream connection reuse or expiry changed")
	}
	if client.CheckRedirect == nil || client.CheckRedirect(nil, nil) != http.ErrUseLastResponse {
		t.Fatal("upstream redirect must be refused")
	}
}

// The input is only present in message_start. Observe the actual emitted
// terminal event, not a client that merges usage fields across responses.
func TestSplitUsage(t *testing.T) {
	for _, counts := range [][2]int{{4, 2}, {13, 7}} {
		ctx := context.Background()
		x, _, err := newBridge(ctx, testJob())
		if err != nil {
			t.Fatal(err)
		}
		var stream strings.Builder
		for _, m := range []object{
			{"type": "message_start", "message": object{"id": "msg", "role": "assistant", "type": "message", "model": "model", "content": []any{}, "usage": object{"input_tokens": counts[0], "output_tokens": 0}}},
			{"type": "content_block_start", "index": 0, "content_block": object{"type": "text", "text": ""}},
			{"type": "content_block_delta", "index": 0, "delta": object{"type": "text_delta", "text": "test"}},
			{"type": "content_block_stop", "index": 0},
			{"type": "message_delta", "usage": object{"output_tokens": counts[1]}, "delta": object{"stop_reason": "end_turn"}},
			{"type": "message_stop"},
		} {
			b, _ := json.Marshal(m)
			fmt.Fprintf(&stream, "data: %s\n\n", b)
		}
		var last object
		u, err := x.consume(ctx, strings.NewReader(stream.String()), func(m object) error { last = m; return nil })
		if err != nil {
			t.Fatal(err)
		}
		state := x.state.Usage()
		if state == nil || state.PromptTokens != counts[0] || state.CompletionTokens != counts[1] {
			t.Fatal("stream state differs")
		}
		actual := asMap(last["usageMetadata"])
		for key, want := range map[string]int{"promptTokenCount": counts[0], "candidatesTokenCount": counts[1], "totalTokenCount": counts[0] + counts[1]} {
			if actual[key] != int64(want) {
				t.Errorf("wrong %s", key)
			}
		}
		if u["input"] != int64(counts[0]) || u["output"] != int64(counts[1]) || u["total"] != int64(counts[0]+counts[1]) {
			t.Error("ledger differs")
		}
	}
}

func TestRefuseLoss(t *testing.T) {
	for _, field := range []string{"previous_response_id", "tools", "systemInstruction", "safetySettings", "store", "cachedContent"} {
		j := testJob()
		j.Body[field] = true
		if _, _, err := newBridge(context.Background(), j); err == nil {
			t.Errorf("accepted %s", field)
		}
	}
}

func TestSubsetsAndUnknown(t *testing.T) {
	u := meter{"input": 10, "cacheRead": 3, "output": 7, "reasoning": 2}
	normalized, err := u.normalized("messages")
	if err != nil || normalized["total"] != 20 || normalized.wire("gemini")["candidatesTokenCount"] != int64(5) {
		t.Error("incorrect subset counts")
	}
	if _, err := (meter{"output": 2}).normalized("messages"); err == nil {
		t.Error("invented input")
	}
	if err := u.read("messages", object{"usage": object{"input_tokens": float64(0)}}); err == nil {
		t.Error("accepted inconsistent counter")
	}
}

func TestProviderWindows(t *testing.T) {
	now := time.Unix(1, 0)
	h := http.Header{}
	h.Set("x-ratelimit-remaining-requests", "0")
	h.Set("x-ratelimit-reset-requests", "3m2s")
	h.Set("anthropic-ratelimit-tokens-remaining", "52")
	h.Set("anthropic-ratelimit-tokens-reset", now.Add(time.Minute).UTC().Format(time.RFC3339))
	if window := windows("chat", h, now); len(window) != 1 || window[0]["reset"] != int64(183) || window[0]["remaining"] != uint64(0) {
		t.Fatal("bad duration")
	}
	if window := windows("messages", h, now); len(window) != 1 || window[0]["reset"] != int64(61) {
		t.Fatal("bad instant")
	}
	if len(windows("gemini", h, now)) != 0 {
		t.Fatal("unsupported reset")
	}
}

func TestEstimateIsNotAnInvoice(t *testing.T) {
	usage := meter{"input": 1000000, "output": 1000000}
	if est := usage.cost("responses", "o3", "default", time.Now()); est == nil || *est <= 0 {
		t.Fatal("known model should be priced")
	}
	for _, pair := range [][2]string{{"o3", "unrecognized"}, {"no-such-bench-model", "default"}} {
		if usage.cost("responses", pair[0], pair[1], time.Now()) != nil {
			t.Fatal("unverified price was used")
		}
	}
}

func TestSeparateBillingEndpoints(t *testing.T) {
	for _, pair := range [][2]string{{"messages", "api.anthropic.com"}, {"responses", "api.openai.com"}, {"xai", "management-api.x.ai"}} {
		q := lookup{Target: pair[0], Project: "sample", Proof: id(), Kind: "usage"}
		req, err := q.query(context.Background(), time.Now().Add(-time.Hour), time.Now(), "")
		if err != nil || req.URL.Host != pair[1] || req.URL.Scheme != "https" || strings.Contains(req.URL.String(), q.Proof) {
			t.Fatal("wrong reporting scope")
		}
		q.Project = "../unknown"
		if _, err = q.query(context.Background(), time.Now(), time.Now(), ""); err == nil {
			t.Fatal("invalid project accepted")
		}
	}
}
