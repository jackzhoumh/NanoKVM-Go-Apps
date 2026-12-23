// Package main is the private AI Dashboard relay. It is never a LAN listener.
package main

import (
	"context"
	"encoding/json"
	"errors"
	"regexp"
	"strings"

	"github.com/QuantumNous/new-api/relaykit/dto"
	rc "github.com/QuantumNous/new-api/relaykit/relayconvert"
	"github.com/QuantumNous/new-api/relaykit/relayconvert/convmeta"
	"github.com/QuantumNous/new-api/relaykit/types"
)

type object = map[string]any

var (
	invalid    = errors.New("invalid request")
	loss       = errors.New("unsupported conversion")
	incomplete = errors.New("missing or inconsistent terminal evidence")
	modelName  = regexp.MustCompile("^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
	formats    = map[string]types.RelayFormat{
		"chat": types.RelayFormatOpenAI, "messages": types.RelayFormatClaude,
		"responses": types.RelayFormatOpenAIResponses, "gemini": types.RelayFormatGemini,
	}
)

// A job is created only by the authenticated local controller. No URL, arbitrary
// headers, file path, redirect policy or alternate credential is accepted.
type job struct {
	Source string
	Target string
	Model  string
	Proof  string
	Stream bool
	Body   object
}

func (j job) dest() string {
	if j.Target == "xai" {
		return "responses"
	}
	return j.Target
}

func asMap(v any) object { m, _ := v.(object); return m }
func array(v any) []any  { a, _ := v.([]any); return a }
func first(v any) object {
	a := array(v)
	if len(a) == 0 {
		return nil
	}
	return asMap(a[0])
}
func str(v any) string { s, _ := v.(string); return s }

func decode(m object, dst any) error {
	b, err := json.Marshal(m)
	if err != nil {
		return err
	}
	return json.Unmarshal(b, dst)
}
func toMap(v any) (object, error) {
	var m object
	raw, err := json.Marshal(v)
	if err != nil || json.Unmarshal(raw, &m) != nil || m == nil {
		return nil, loss
	}
	return m, nil
}

func requestDTO(f string) any {
	switch f {
	case "chat":
		return new(dto.GeneralOpenAIRequest)
	case "messages":
		return new(dto.ClaudeRequest)
	case "responses":
		return new(dto.OpenAIResponsesRequest)
	case "gemini":
		return new(dto.GeminiChatRequest)
	}
	return nil
}
func responseDTO(f string, stream bool) any {
	switch f {
	case "chat":
		if stream {
			return new(dto.ChatCompletionsStreamResponse)
		}
		return new(dto.OpenAITextResponse)
	case "messages":
		return new(dto.ClaudeResponse)
	case "responses":
		if stream {
			return new(dto.ResponsesStreamResponse)
		}
		return new(dto.OpenAIResponsesResponse)
	case "gemini":
		return new(dto.GeminiChatResponse)
	}
	return nil
}

func (j job) prepare(ctx context.Context, meta *convmeta.Values) (object, error) {
	src, dst := j.Source, j.dest()
	if formats[src] == "" || formats[dst] == "" || j.Body == nil || !modelName.MatchString(j.Model) || j.Proof == "" || len(j.Proof) > 4096 || strings.ContainsAny(j.Proof, "\r\n") {
		return nil, invalid
	}
	b := j.Body
	if !allowedInput(b, 0) || !singleCandidate(b) {
		return nil, loss
	}
	// Native protocols can pass through inline images and local function tools.
	// Hosted tools would introduce extra charges or additional network targets.
	if tools, ok := b["tools"]; ok {
		if array(tools) == nil {
			return nil, loss
		}
		for _, tool := range array(tools) {
			obj := asMap(tool)
			switch src {
			case "gemini":
				if len(obj) != 1 || obj["functionDeclarations"] == nil {
					return nil, loss
				}
			case "messages":
				if obj["type"] != nil && obj["type"] != "custom" {
					return nil, loss
				}
			default:
				if obj["type"] != "function" {
					return nil, loss
				}
			}
		}
	}
	if src != "gemini" && b["stream"] != nil && b["stream"] != j.Stream {
		return nil, loss
	}

	// A server-side reference belongs to an account, not a route alias.
	for _, k := range []string{"previous_response_id", "conversation", "background", "cachedContent", "continuationToken", "file_id", "web_search_options"} {
		if _, ok := b[k]; ok {
			return nil, loss
		}
	}
	if b["store"] != nil && b["store"] != false {
		return nil, loss
	}
	if src != dst {
		for k := range b {
			switch k {
			case "tools", "model", "messages", "input", "contents", "stream", "store", "max_tokens", "max_output_tokens", "max_completion_tokens":
			case "stream_options":
				if opt := asMap(b[k]); len(opt) != 1 || opt["include_usage"] != true {
					return nil, loss
				}
			default:
				return nil, loss
			}
		}
		original := b
		if _, err := evidence(src, b); err != nil {
			return nil, err
		}
		req := requestDTO(src)
		if decode(b, req) != nil {
			return nil, invalid
		}
		result, err := rc.ConvertRequest(ctx, meta, formats[dst], req)
		if err != nil || result == nil || len(result.Diagnostics) > 0 {
			return nil, loss
		}
		b, err = toMap(result.Value)
		if err != nil {
			return nil, loss
		}
		if err = verifyFeatures(src, dst, original, b); err != nil {
			return nil, err
		}

	}
	if dst != "gemini" {
		b["model"] = j.Model
		b["stream"] = j.Stream
	}
	if dst == "messages" && b["max_tokens"] == nil {
		b["max_tokens"] = 1024
	}
	if dst == "responses" {
		b["store"] = false
	}
	if dst == "chat" && j.Stream {
		b["stream_options"] = object{"include_usage": true}
	}
	return b, nil
}

// Budgeting and conversion both assume a single answer. The private
// transport rechecks that assumption before any provider sees the payload.
func singleCandidate(b object) bool {
	one := func(v any) bool { return v == nil || v == float64(1) || v == 1 }
	return one(b["n"]) && one(b["best_of"]) &&
		one(asMap(b["generationConfig"])["candidateCount"]) && b["generation_config"] == nil
}

type bridge struct {
	incoming, outgoing toolTrace
	j                  job
	meta               *convmeta.Values
	state              *rc.ResponseStreamState
	counts             meter
	finished, stop     bool
	held               []object
	pending, usageTail bool
	actual, tier       string
	role               bool
}

func newBridge(ctx context.Context, j job) (*bridge, object, error) {
	m := &convmeta.Values{
		OriginModelName: j.Model, UpstreamModelName: j.Model, IsStream: j.Stream,
		ChannelMetaAttached: true, ClaudeConvertInfo: &convmeta.ClaudeConvertInfo{LastMessagesType: convmeta.LastMessageTypeNone},
		Options: &convmeta.Options{Claude: convmeta.ClaudeOptions{DefaultMaxTokens: func(string) int { return 1024 }}, ToolLossPolicy: types.ConversionLossPolicyStrict},
	}
	b, err := j.prepare(ctx, m)
	if err != nil {
		return nil, nil, err
	}
	x := &bridge{j: j, meta: m, counts: meter{}, actual: j.Model, tier: str(j.Body["service_tier"])}
	if j.Stream && j.dest() != j.Source {
		x.state, err = rc.NewResponseStreamState(formats[j.dest()], formats[j.Source], rc.ResponseStreamOptions{ID: id(), Model: j.Model, EmitSequenceNumber: true})
	}
	return x, b, err
}

func (x *bridge) convert(ctx context.Context, m object, final bool) ([]object, error) {
	j := x.j
	if j.dest() == j.Source {
		if final {
			return nil, nil
		}
		return []object{m}, nil
	}
	var results []rc.ResponseResult
	var err error
	if final {
		results, err = rc.FinalizeStreamResponse(ctx, x.meta, x.state)
	} else {
		raw := responseDTO(j.dest(), j.Stream)
		if decode(m, raw) != nil {
			return nil, incomplete
		}
		if j.Stream {
			results, err = rc.ConvertStreamResponseChunk(ctx, x.meta, x.state, raw)
		} else {
			r, e := rc.ConvertResponse(ctx, x.meta, formats[j.Source], raw)
			if e != nil || r == nil {
				return nil, loss
			}
			results = []rc.ResponseResult{*r}
		}
	}
	if err != nil {
		return nil, loss
	}
	var out []object
	for _, r := range results {
		if len(r.Diagnostics) > 0 {
			return nil, loss
		}
		o, e := toMap(r.Value)
		if e != nil {
			return nil, e
		}
		out = append(out, o)
	}
	return out, nil
}

func allowedInput(v any, depth int) bool {
	if depth > 48 {
		return false
	}
	switch a := v.(type) {
	case map[string]any:
		if a["type"] == "image" {
			source := asMap(a["source"])
			if source["type"] != "base64" || !validInline(source, "media_type") {
				return false
			}
		}
		for k, child := range a {
			switch k {
			case "audio", "modalities", "audio_url_input", "input_audio", "file_uri", "fileUri", "file_id", "file_url", "fileData", "file_data", "cached_content", "continuation_token", "mcp_servers", "web_search_options", "computer_use", "audio_url", "tool_resources", "container", "background", "previous_response_id":
				return false
			case "url", "image_url":
				if s, ok := child.(string); ok {
					if _, _, err := inline(s); err != nil {
						return false
					}
				}
			case "inlineData":
				if !validInline(asMap(child), "mimeType") {
					return false
				}
			case "inline_data":
				if !validInline(asMap(child), "mime_type") {
					return false
				}
			}
			if !allowedInput(child, depth+1) {
				return false
			}
		}
	case []any:
		for _, child := range a {
			if !allowedInput(child, depth+1) {
				return false
			}
		}
	}
	return true
}
