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

// Independent wire examples for a model asking its client to run a function.
// Terminal usage is intentionally split for the Messages stream.
func toolResponse(protocol string, stream bool) string {
	var plain string
	var segments []string
	switch protocol {
	case "chat":
		plain = `{"id":"chatcmpl-x","model":"example","object":"chat.completion","choices":[{"index":0,"message":{"role":"assistant","tool_calls":[{"id":"call_1","type":"function","function":{"name":"double_n","arguments":"{\"n\":2}"}}]},"finish_reason":"tool_calls"}],"usage":{"prompt_tokens":13,"completion_tokens":7,"total_tokens":20}}`
		segments = []string{
			`{"id":"chatcmpl-x","object":"chat.completion.chunk","model":"example","choices":[{"index":0,"delta":{"role":"assistant","tool_calls":[{"index":0,"id":"call_1","type":"function","function":{"name":"double_n","arguments":"{\"n\":"}}]}}]}`,
			`{"id":"chatcmpl-x","object":"chat.completion.chunk","model":"example","choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":"2}"}}]}}]}`,
			`{"id":"chatcmpl-x","object":"chat.completion.chunk","model":"example","choices":[{"index":0,"delta":{},"finish_reason":"tool_calls"}]}`,
			`{"id":"chatcmpl-x","object":"chat.completion.chunk","model":"example","choices":[],"usage":{"prompt_tokens":13,"completion_tokens":7,"total_tokens":20}}`, "[DONE]"}
	case "responses":
		item := `{"type":"function_call","id":"fc_1","call_id":"call_1","name":"double_n","arguments":"{\"n\":2}","status":"completed"}`
		plain = `{"id":"resp_x","object":"response","model":"example","status":"completed","output":[` + item + `],"usage":{"input_tokens":13,"output_tokens":7,"total_tokens":20}}`
		segments = []string{
			`{"type":"response.created","response":{"id":"resp_x","object":"response","model":"example","status":"in_progress","output":[]}}`,
			`{"type":"response.output_item.added","output_index":0,"item":{"type":"function_call","id":"fc_1","call_id":"call_1","name":"double_n","arguments":"","status":"in_progress"}}`,
			`{"type":"response.function_call_arguments.delta","output_index":0,"item_id":"fc_1","delta":"{\"n\":"}`,
			`{"type":"response.function_call_arguments.delta","output_index":0,"item_id":"fc_1","delta":"2}"}`,
			`{"type":"response.function_call_arguments.done","output_index":0,"item_id":"fc_1","arguments":"{\"n\":2}"}`,
			`{"type":"response.output_item.done","output_index":0,"item":` + item + `}`,
			`{"type":"response.completed","response":` + plain + `}`}
	case "messages":
		plain = `{"id":"msg_x","type":"message","role":"assistant","model":"example","content":[{"type":"tool_use","id":"call_1","name":"double_n","input":{"n":2}}],"stop_reason":"tool_use","usage":{"input_tokens":13,"output_tokens":7}}`
		segments = []string{
			`{"type":"message_start","message":{"id":"msg_x","role":"assistant","type":"message","model":"example","content":[],"usage":{"input_tokens":13,"output_tokens":0}}}`,
			`{"type":"content_block_start","index":0,"content_block":{"type":"tool_use","id":"call_1","name":"double_n","input":{}}}`,
			`{"type":"content_block_delta","index":0,"delta":{"type":"input_json_delta","partial_json":"{\"n\":"}}`,
			`{"type":"content_block_delta","index":0,"delta":{"type":"input_json_delta","partial_json":"2}"}}`,
			`{"type":"content_block_stop","index":0}`,
			`{"type":"message_delta","usage":{"output_tokens":7},"delta":{"stop_reason":"tool_use"}}`,
			`{"type":"message_stop"}`}
	case "gemini":
		plain = `{"candidates":[{"index":0,"content":{"role":"model","parts":[{"functionCall":{"id":"call_1","name":"double_n","args":{"n":2}}}]},"finishReason":"STOP"}],"modelVersion":"example","usageMetadata":{"promptTokenCount":13,"candidatesTokenCount":7,"totalTokenCount":20}}`
		segments = []string{plain}
	}
	if !stream {
		return plain
	}
	var s strings.Builder
	for _, m := range segments {
		fmt.Fprintf(&s, "data: %s\n\n", m)
	}
	return s.String()
}

func TestToolOutput(t *testing.T) {
	for src := range formats {
		for _, dst := range []string{"chat", "responses", "messages", "gemini", "xai"} {
			for _, stream := range []bool{true, false} {
				t.Run(fmt.Sprintf("%s-%s-%v", src, dst, stream), func(t *testing.T) {
					ctx := context.Background()
					meta := testJob()
					meta.Source = src
					meta.Target = dst
					meta.Stream = stream
					meta.Body = object{"messages": []any{object{"role": "user", "content": "double"}}}
					if src == "gemini" {
						meta.Body = testJob().Body
					}
					if src == "responses" {
						meta.Body = object{"input": "double"}
					}
					if src != "gemini" {
						meta.Body["model"] = "demo"
						meta.Body["stream"] = stream
					}
					x, _, err := newBridge(ctx, meta)
					if err != nil {
						t.Fatal(err)
					}
					events := []object{}
					u, err := x.consume(ctx, strings.NewReader(toolResponse(meta.dest(), stream)), func(o object) error {
						data, _ := json.Marshal(o)
						var copy object
						json.Unmarshal(data, &copy)
						events = append(events, copy)
						return nil
					})
					wire, _ := json.Marshal(events)
					if err != nil || u["input"] != 13 || u["output"] != 7 || !validTool(src, stream, events) {
						t.Errorf("bad tool result %v %s", err, wire)
					}
				})
			}
		}
	}
}

func validTool(src string, stream bool, events []object) bool {
	var name, ref, args string
	for _, m := range events {
		switch src {
		case "chat":
			c := first(m["choices"])
			body := asMap(c["message"])
			if stream {
				body = asMap(c["delta"])
			}
			for _, t := range array(body["tool_calls"]) {
				f := asMap(t)
				if id := str(f["id"]); id != "" {
					if ref != "" && id != ref {
						return false
					}
					ref = id
				}
				name += str(asMap(f["function"])["name"])
				args += str(asMap(f["function"])["arguments"])
			}
		case "messages":
			c := first(m["content"])
			if stream {
				c = asMap(m["content_block"])
				args += str(asMap(m["delta"])["partial_json"])
			}
			if c["type"] == "tool_use" {
				name += str(c["name"])
				ref += str(c["id"])
				if !stream {
					b, _ := json.Marshal(c["input"])
					args += string(b)
				}
			}
		case "responses":
			c := first(m["output"])
			if stream {
				if m["type"] == "response.output_item.added" {
					c = asMap(m["item"])
				}
				if m["type"] == "response.function_call_arguments.delta" {
					args += str(m["delta"])
				}
			}
			if c["type"] == "function_call" {
				ref += str(c["call_id"])
				name += str(c["name"])
				args += str(c["arguments"])
			}
		case "gemini":
			f := asMap(first(asMap(first(m["candidates"])["content"])["parts"])["functionCall"])
			if f != nil {
				name += str(f["name"])
				if id := str(f["id"]); id != "" {
					if ref != "" && id != ref {
						return false
					}
					ref = id
				}
				b, _ := json.Marshal(f["args"])
				args += string(b)
			}
		}
	}
	var a object
	return name == "double_n" && ref == "call_1" && json.Unmarshal([]byte(args), &a) == nil && len(a) == 1 && a["n"] == float64(2)
}

func TestFaultClasses(t *testing.T) {
	for _, r := range []struct {
		target     string
		status     int
		code, want string
	}{
		{"chat", 429, "credit_balance_exhausted", "exhausted"},
		{"responses", 429, "project_spend_limit_exceeded", "spendLimit"},
		{"responses", 429, "slow_down", "limit"},
		{"xai", 402, "", "billingUnknown"},
		{"gemini", 429, "credit_balance_exhausted", "limit"},
		{"messages", 403, "", "permission"},
	} {
		body := strings.NewReader(fmt.Sprintf(`{"error":{"code":"%s","message":"discard"}}`, r.code))
		if got := fault(r.target, r.status, body); got != r.want {
			t.Fatal(got)
		}
	}
	if fault("responses", 402, strings.NewReader(strings.Repeat(" ", 17000))) != "billingUnknown" {
		t.Fatal("accepted oversized error")
	}
}

func TestOnlyInlineMedia(t *testing.T) {
	for _, s := range []string{"https://example.invalid/media", "data:image/svg+xml;base64,YQ==", "data:image/png;base64,YQ=="} {
		if _, _, err := inline(s); err == nil {
			t.Fatal("unsafe media accepted")
		}
	}
}

func TestRejectBeforeDispatch(t *testing.T) {
	offline(t, func(*http.Request) *http.Response {
		t.Fatal("unsupported body reached the provider")
		return nil
	})
	for _, body := range []object{
		{"n": 2},
		{"generationConfig": object{"candidateCount": 2}},
		{"inlineData": object{"mimeType": "image/png", "data": "YWJj"}},
		{"type": "image", "source": object{"type": "url", "url": "https://example.invalid/image"}},
		{"image_url": "data:image/svg+xml;base64,YWJj"},
		{"file_url": "https://example.invalid/file"},
		{"file_data": object{"file_uri": "invalid"}},
	} {
		j := testJob()
		j.Source = j.Target
		j.Body = body
		if result := relay(t.Context(), j, nil); result["status"] != 422 || result["attempts"] != 0 {
			t.Fatal("malformed native request accepted")
		}
	}
}

func TestContradictoryToolStream(t *testing.T) {
	for _, format := range []string{"responses", "chat", "messages"} {
		t.Run(format, func(t *testing.T) {
			for _, wire := range brokenToolStreams(format) {
				j := testJob()
				j.Source, j.Target = format, format
				x, _, err := newBridge(t.Context(), j)
				if err != nil {
					t.Fatal(err)
				}
				_, err = x.consume(t.Context(), strings.NewReader(wire), func(m object) error {
					if terminal(format, m, true) {
						t.Fatal("forwarded success before validating entire tool stream")
					}
					return nil
				})
				if err == nil {
					t.Fatal("accepted conflicting tool evidence")
				}
			}
		})
	}
}

func brokenToolStreams(format string) []string {
	wire := toolResponse(format, true)
	switch format {
	case "responses":
		return []string{
			strings.Replace(wire, `"item_id":"fc_1"`, `"item_id":"other"`, 1),
			strings.Replace(wire, `"arguments":"{\"n\":2}"`, `"arguments":"{\"n\":3}"`, 1),
			strings.Replace(wire, "response.output_item.done", "unrelated", 1),
			strings.Replace(wire, `"output_index":0`, `"output_index":0.1`, 1),
		}
	case "chat":
		return []string{
			strings.Replace(wire, `"id":"call_1"`, `"id":""`, 1),
			strings.Replace(wire, `"index":0,"function"`, `"index":1,"function"`, 1),
			strings.Replace(wire, `data: [DONE]`, `data: {"choices":[{"finish_reason":"stop"}]}`+"\n\ndata: [DONE]", 1),
		}
	default:
		return []string{
			strings.Replace(wire, "content_block_stop", "ignored", 1),
			strings.Replace(wire, `"index":0`, `"index":-1`, 1),
		}
	}
}

func TestInterleavedTools(t *testing.T) {
	var trace toolTrace
	for _, part := range []struct {
		n              int
		id, name, args string
	}{
		{0, "left", "double", `{"x":`}, {1, "right", "double", `{"x":`},
		{1, "", "", "1}"}, {0, "", "", "2}"},
	} {
		if trace.add(part.n, part.id, part.name, part.args) != nil {
			t.Fatal("valid interleaved tools rejected")
		}
	}
	var expected toolTrace
	if expected.add(0, "left", "double", object{"x": 2}) != nil ||
		expected.add(1, "right", "double", object{"x": 1}) != nil ||
		!trace.equivalent(&expected) || trace.add(2, "left", "double", "{}") == nil {
		t.Fatal("interleaved call identity or arguments not preserved")
	}
}

func TestPartialObservations(t *testing.T) {
	parts := meter{"input": 3, "cacheRead": 7, "cacheWrite": 2}
	v := parts.observed("messages")
	if _, known := v["output"]; known || v["input"] != 12 || parts["input"] != 3 {
		t.Fatal("lost input or reported missing output as zero")
	}
	if _, err := parts.normalized("messages"); err == nil {
		t.Fatal("accepted incomplete counts")
	}
	if _, known := (meter{"reasoning": 3}).observed("gemini")["output"]; known {
		t.Fatal("inferred missing output")
	}
}

func TestInvoiceTotals(t *testing.T) {
	cycle := previousMonth(time.Now().UTC())
	paid := object{"invoiceId": id(), "teamId": "team", "invoiceStatus": "PAID", "total": "135",
		"monthly": object{"billingCycle": object{"year": float64(cycle.Year()), "month": float64(cycle.Month())}}}
	pending := object{"invoiceId": id(), "teamId": "team", "invoiceStatus": "PENDING", "total": "500", "monthly": paid["monthly"]}
	doc := object{"invoices": []any{paid, pending}}
	result := invoiceTotals("team", cycle, doc)
	if result["paidCount"] != 1 || result["paidCents"] != int64(135) || len(result) != 5 {
		t.Fatal("incorrect monthly aggregate")
	}
	if invoiceTotals("other", cycle, doc)["status"] != 502 || invoiceTotals("team", cycle.AddDate(0, 1, 0), doc)["status"] != 502 {
		t.Fatal("wrong team or month")
	}
	doc["invoices"] = []any{paid, paid}
	if invoiceTotals("team", cycle, doc)["status"] != 502 {
		t.Fatal("duplicate invoice")
	}
}
