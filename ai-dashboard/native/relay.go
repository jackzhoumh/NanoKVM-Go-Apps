package main

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strings"
	"time"
)

const maxBody = 4 << 20

var hosts = map[string]string{"chat": "api.openai.com", "responses": "api.openai.com", "messages": "api.anthropic.com", "gemini": "generativelanguage.googleapis.com", "xai": "api.x.ai"}

func (j job) endpoint() string {
	path := map[string]string{"chat": "/v1/chat/completions", "responses": "/v1/responses", "messages": "/v1/messages"}[j.dest()]
	if j.dest() == "gemini" {
		path = "/v1beta/models/" + j.Model
		if j.Stream {
			path += ":streamGenerateContent?alt=sse"
		} else {
			path += ":generateContent"
		}
	}
	return "https://" + hosts[j.Target] + path
}

func authorize(req *http.Request, target, proof string) {
	switch target {
	case "messages":
		req.Header.Set("x-api-key", proof)
		req.Header.Set("anthropic-version", "2023-06-01")
	case "gemini":
		req.Header.Set("x-goog-api-key", proof)
	default:
		req.Header.Set("Authorization", "Bearer "+proof)
	}
}

func terminal(f string, m object, stream bool) bool {
	switch f {
	case "chat":
		return str(first(m["choices"])["finish_reason"]) != ""
	case "gemini":
		return str(first(m["candidates"])["finishReason"]) != ""
	case "messages":
		if stream {
			return m["type"] == "message_stop"
		}
		return str(m["stop_reason"]) != ""
	case "responses":
		if stream {
			return m["type"] == "response.completed" && asMap(m["response"])["status"] == "completed"
		}
		return m["status"] == "completed"
	}
	return false
}

func (x *bridge) accept(ctx context.Context, m object, emit func(object) error) error {
	f := x.j.dest()
	if m["error"] != nil || m["type"] == "error" || m["type"] == "response.failed" || m["type"] == "response.incomplete" || x.stop {
		return incomplete
	}
	if len(array(m["choices"])) > 1 || len(array(m["candidates"])) > 1 {
		return loss
	}
	if x.finished {
		// Only Chat can report its final counts separately after the
		// terminal choice. No subsequent content is allowed in this frame.
		choices := array(m["choices"])
		if f != "chat" || x.usageTail || choices == nil || len(choices) != 0 || asMap(m["usage"]) == nil {
			return incomplete
		}
		x.usageTail = true
	}
	for _, part := range []object{m, asMap(m["message"]), asMap(m["response"])} {
		if name := str(part["model"]); modelName.MatchString(name) {
			x.actual = name
		}
		if name := str(part["modelVersion"]); modelName.MatchString(name) {
			x.actual = name
		}
		if tier := str(part["service_tier"]); tier != "" {
			x.tier = tier
		}
	}
	if err := x.incoming.read(f, x.j.Stream, m); err != nil {
		return err
	}
	if err := x.counts.read(f, m); err != nil {
		return err
	}
	if terminal(f, m, x.j.Stream) {
		x.finished = true
	}
	if f == "messages" && m["type"] == "message_delta" && str(asMap(m["delta"])["stop_reason"]) != "" {
		if x.pending {
			return incomplete
		}
		x.pending = true
	}
	if f == "messages" && x.j.Stream && x.finished && !x.pending {
		return incomplete
	}
	results, err := x.convert(ctx, m, false)
	if err != nil {
		return err
	}
	for _, o := range results {
		if err = x.send(o, emit); err != nil {
			return err
		}
	}
	return nil
}

// Only the tail is held until transport EOF and all required terminal events.
// In particular Chat can send usage in a separate chunk after finish_reason.
func (x *bridge) send(m object, emit func(object) error) error {
	j := x.j
	if j.Source == "responses" && asMap(m["Payload"]) != nil {
		m = asMap(m["Payload"])
	}
	if err := x.outgoing.read(j.Source, j.Stream, m); err != nil {
		return err
	}
	if j.Source == "chat" && j.dest() == "gemini" && j.Stream && !x.role {
		if chunk := asMap(first(m["choices"])["delta"]); chunk != nil && chunk["content"] != nil {
			chunk["role"] = "assistant"
			x.role = true
		}
	}
	if j.Source != j.dest() {
		delete(m, "usage")
		delete(m, "usageMetadata")
		if sub := asMap(m["message"]); sub != nil {
			delete(sub, "usage")
		}
	}
	if !j.Stream || len(x.held) > 0 || terminal(j.Source, m, true) || m["type"] == "message_delta" {
		if len(x.held) >= 32 {
			return incomplete
		}
		x.held = append(x.held, m)
		return nil
	}
	return emit(m)
}

func (x *bridge) complete(ctx context.Context, emit func(object) error) (meter, error) {
	j := x.j
	if !x.finished || j.Stream && j.dest() == "chat" && !x.stop {
		return nil, incomplete
	}
	if j.Stream {
		last, err := x.convert(ctx, nil, true)
		if err != nil {
			return nil, err
		}
		for _, o := range last {
			if err = x.send(o, emit); err != nil {
				return nil, err
			}
		}
	}
	u, err := x.counts.normalized(j.dest())
	if err != nil {
		return nil, err
	}
	if x.state != nil {
		if seen := x.state.Usage(); seen != nil {
			if (seen.PromptTokens != 0 && int64(seen.PromptTokens) != u["input"]) ||
				(seen.CompletionTokens != 0 && int64(seen.CompletionTokens) != u["output"]) {
				return nil, incomplete
			}
		}
	}
	if !x.incoming.equivalent(&x.outgoing) {
		return nil, loss
	}
	if len(x.held) == 0 {
		return nil, incomplete
	}
	done, reported := false, false
	for _, o := range x.held {
		if terminal(j.Source, o, j.Stream) {
			done = true
		}
		if j.Source == j.dest() {
			reported = true
			continue
		}
		body, key := o, "usage"
		switch j.Source {
		case "gemini":
			if !terminal("gemini", o, j.Stream) {
				continue
			}
			key = "usageMetadata"
		case "messages":
			if j.Stream && o["type"] != "message_delta" {
				continue
			}
		case "responses":
			if j.Stream {
				if o["type"] != "response.completed" {
					continue
				}
				body = asMap(o["response"])
			}
		case "chat":
			if j.Stream && len(array(o["choices"])) != 0 {
				continue
			}
		}
		if body == nil {
			return nil, incomplete
		}
		body[key] = u.wire(j.Source)
		reported = true
	}
	if j.Source == "chat" && j.Stream && !reported {
		m := x.held[0]
		x.held = append(x.held, object{"id": m["id"], "object": "chat.completion.chunk", "created": m["created"], "model": m["model"], "choices": []any{}, "usage": u.wire("chat")})
		reported = true
	}
	if !done || !reported {
		return nil, incomplete
	}
	for _, o := range x.held {
		if err = emit(o); err != nil {
			return nil, err
		}
	}
	return u, nil
}

func (x *bridge) consume(ctx context.Context, body io.Reader, emit func(object) error) (meter, error) {
	limited := &io.LimitedReader{R: body, N: maxBody + 1}
	if x.j.Stream {
		scanner := bufio.NewScanner(limited)
		scanner.Buffer(make([]byte, 4096), maxBody)
		var event bytes.Buffer
		for scanner.Scan() {
			line := scanner.Bytes()
			if bytes.HasPrefix(line, []byte("data:")) {
				if event.Len() > 0 {
					event.WriteByte('\n')
				}
				event.Write(bytes.TrimSpace(line[5:]))
			} else if len(line) == 0 && event.Len() > 0 {
				if event.String() == "[DONE]" {
					if x.stop || x.j.dest() != "chat" {
						return nil, incomplete
					}
					x.stop = true
				} else {
					var m object
					if json.Unmarshal(event.Bytes(), &m) != nil || m == nil {
						return nil, incomplete
					}
					if err := x.accept(ctx, m, emit); err != nil {
						return nil, err
					}
				}
				event.Reset()
			}
		}
		if scanner.Err() != nil || event.Len() != 0 {
			return nil, incomplete
		}
	} else {
		var m object
		b, err := io.ReadAll(limited)
		if err != nil || json.Unmarshal(b, &m) != nil || m == nil {
			return nil, incomplete
		}
		if err = x.accept(ctx, m, emit); err != nil {
			return nil, err
		}
	}
	if limited.N == 0 {
		return nil, incomplete
	}
	return x.complete(ctx, emit)
}

func relay(ctx context.Context, j job, emit func(object) error) object {
	start := time.Now()
	x, b, err := newBridge(ctx, j)
	if err != nil {
		return object{"status": 422, "reason": "unsupported", "attempts": 0}
	}
	raw, err := json.Marshal(b)
	if err != nil || len(raw) > maxBody {
		return object{"status": 413, "attempts": 0}
	}
	req, err := http.NewRequestWithContext(ctx, "POST", j.endpoint(), bytes.NewReader(raw))
	if err != nil {
		return object{"status": 400, "attempts": 0}
	}
	authorize(req, j.Target, j.Proof)
	req.Header.Set("Content-Type", "application/json")
	req.GetBody = nil
	result := object{"status": 502, "reason": "connection", "attempts": 1}
	r, err := client.Do(req)
	if err != nil {
		if errors.Is(err, context.DeadlineExceeded) {
			result["reason"] = "timeout"
		}
		return result
	}
	defer r.Body.Close()
	result["windows"] = windows(j.Target, r.Header, time.Now())
	if r.StatusCode != 200 {
		if r.StatusCode >= 400 {
			result["status"] = r.StatusCode
		}
		if n := retrySeconds(r.Header); n > 0 {
			result["retryAfter"] = n
		}
		result["reason"] = fault(j.Target, r.StatusCode, r.Body)
		return result
	}
	if j.Stream != strings.HasPrefix(r.Header.Get("Content-Type"), "text/event-stream") {
		return result
	}
	u, err := x.consume(ctx, r.Body, emit)
	if err != nil {
		result["reason"] = "incomplete"
		if err == loss {
			result["reason"] = "loss"
		}
		result["observed"] = x.counts.observed(j.dest())
		return result
	}
	return object{"status": 200, "attempts": 1, "windows": result["windows"], "usage": u, "priceVersion": priceVersion, "estimatedUsd": u.cost(j.Target, x.actual, x.tier, start), "actualModel": x.actual}
}
