package main

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"net/http"
	"reflect"
	"strings"

	rc "github.com/QuantumNous/new-api/relaykit/relayconvert"
	"github.com/QuantumNous/new-api/relaykit/types"
)

// Only local bytes enter the public resolver. Never open files or fetch URLs.
func inline(s string) (string, string, error) {
	prefix, data, ok := strings.Cut(s, ",")
	if !ok || len(data) > maxBody || data == "" {
		return "", "", loss
	}
	mime := strings.TrimSuffix(strings.TrimPrefix(prefix, "data:"), ";base64")
	if prefix != "data:"+mime+";base64" || (mime != "image/png" && mime != "image/jpeg" && mime != "image/webp") {
		return "", "", loss
	}
	raw, err := base64.StdEncoding.Strict().DecodeString(data)
	if err != nil || http.DetectContentType(raw) != mime {
		return "", "", loss
	}
	return data, mime, nil
}

func validInline(part object, mimeKey string) bool {
	_, _, err := inline("data:" + str(part[mimeKey]) + ";base64," + str(part["data"]))
	return err == nil
}

func init() {
	rc.SetMediaResolver(rc.MediaResolver{
		GetBase64Data: func(_ context.Context, f types.FileSource, _ ...string) (string, string, error) {
			item, ok := f.(*types.Base64Source)
			if !ok {
				return "", "", loss
			}
			data := item.Base64Data
			if !strings.HasPrefix(data, "data:") {
				data = "data:" + item.MimeType + ";base64," + data
			}
			return inline(data)
		},
		DecodeBase64FileData: inline,
	})
}

func keys(o object, allowed string) bool {
	for k := range o {
		if !strings.Contains(" "+allowed+" ", " "+k+" ") || strings.ContainsAny(k, " \t\n") {
			return false
		}
	}
	return true
}

// Convert only the schema subset shared by the four tool dialects.
func schema(m object) object {
	if !keys(m, "type properties description required items enum") {
		return nil
	}
	kind := strings.ToLower(str(m["type"]))
	switch kind {
	case "object", "array", "string", "integer", "number", "boolean":
	default:
		return nil
	}
	out := object{}
	for k, v := range m {
		out[k] = v
	}
	out["type"] = kind
	if props, ok := m["properties"]; ok {
		if asMap(props) == nil {
			return nil
		}
		p := object{}
		for k, v := range asMap(props) {
			sub := schema(asMap(v))
			if sub == nil {
				return nil
			}
			p[k] = sub
		}
		out["properties"] = p
	}
	if _, ok := m["items"]; ok {
		sub := schema(asMap(m["items"]))
		if sub == nil {
			return nil
		}
		out["items"] = sub
	}
	return out
}

func functions(format string, b object) ([]object, error) {
	var out []object
	for _, v := range array(b["tools"]) {
		o := asMap(v)
		decls := []any{v}
		switch format {
		case "gemini":
			decls = array(o["functionDeclarations"])
			if len(decls) == 0 || len(o) != 1 {
				return nil, loss
			}
		case "chat":
			if !keys(o, "type function") || o["type"] != "function" {
				return nil, loss
			}
			decls = []any{o["function"]}
		}
		for _, decl := range decls {
			f := asMap(decl)
			if !keys(f, "type name description parameters parametersJsonSchema input_schema") || !modelName.MatchString(str(f["name"])) {
				return nil, loss
			}
			var shape object
			for _, k := range []string{"parameters", "parametersJsonSchema", "input_schema"} {
				if f[k] != nil {
					if shape != nil {
						return nil, loss
					}
					shape = schema(asMap(f[k]))
					if shape == nil {
						return nil, loss
					}
				}
			}
			if shape == nil {
				return nil, loss
			}
			out = append(out, object{"name": f["name"], "description": str(f["description"]), "schema": shape})
		}
	}
	return out, nil
}

type proof struct {
	Turns  []object
	Calls  []string
	Names  []string
	Paired map[int]bool
}

func (p *proof) call(id, name string, input any) error {
	if s, ok := input.(string); ok {
		if json.Unmarshal([]byte(s), &input) != nil {
			return loss
		}
	}
	if asMap(input) == nil || name == "" {
		return loss
	}
	for _, prev := range p.Calls {
		if id != "" && prev == id {
			return loss
		}
	}
	p.Calls = append(p.Calls, id)
	p.Names = append(p.Names, name)
	p.Turns = append(p.Turns, object{"call": name, "args": input})
	return nil
}

func (p *proof) result(id, name string, value any) error {
	index := -1
	for i, ref := range p.Calls {
		if !p.Paired[i] && ref == id && (name == "" || name == p.Names[i]) {
			if index >= 0 {
				return loss
			}
			index = i
		}
	}
	if index < 0 || value == nil {
		return loss
	}
	if m := asMap(value); m != nil && len(m) == 1 && m["content"] != nil {
		value = m["content"]
	}
	if s, ok := value.(string); ok {
		var m object
		if json.Unmarshal([]byte(s), &m) == nil && m != nil {
			value = m
		}
	}
	p.Paired[index] = true
	p.Turns = append(p.Turns, object{"result": value, "link": index})
	return nil
}

func (p *proof) block(role string, b object) error {
	var media string
	if fn := asMap(b["functionCall"]); fn != nil && len(b) == 1 && keys(fn, "id name args") {
		if role != "assistant" {
			return loss
		}
		return p.call(str(fn["id"]), str(fn["name"]), fn["args"])
	}
	if fn := asMap(b["functionResponse"]); fn != nil && len(b) == 1 && keys(fn, "id name response") {
		if role != "user" {
			return loss
		}
		return p.result(str(fn["id"]), str(fn["name"]), fn["response"])
	}
	if b["detail"] != nil && b["detail"] != "auto" {
		return loss
	}
	switch str(b["type"]) {
	case "tool_use":
		if !keys(b, "type id name input") || role != "assistant" || str(b["id"]) == "" {
			return loss
		}
		return p.call(str(b["id"]), str(b["name"]), b["input"])
	case "tool_result":
		if !keys(b, "type tool_use_id content") || role != "user" {
			return loss
		}
		return p.result(str(b["tool_use_id"]), "", b["content"])
	case "image":
		m := asMap(b["source"])
		if !keys(b, "type source") || !keys(m, "type media_type data") || m["type"] != "base64" {
			return loss
		}
		media = "data:" + str(m["media_type"]) + ";base64," + str(m["data"])
	case "input_image", "image_url":
		if !keys(b, "type image_url detail") {
			return loss
		}
		media = str(b["image_url"])
		if m := asMap(b["image_url"]); m != nil {
			if !keys(m, "url detail") || m["detail"] != nil && m["detail"] != "auto" {
				return loss
			}
			media = str(m["url"])
		}
	default:
		if m := asMap(b["inlineData"]); m != nil && len(b) == 1 && keys(m, "mimeType data") {
			media = "data:" + str(m["mimeType"]) + ";base64," + str(m["data"])
		} else if keys(b, "type text") && b["text"] != nil && (b["type"] == nil || b["type"] == "text" || b["type"] == "input_text" || b["type"] == "output_text") {
			if _, ok := b["text"].(string); !ok {
				return loss
			}
			p.Turns = append(p.Turns, object{"role": role, "text": b["text"]})
			return nil
		} else {
			return loss
		}
	}
	if role != "user" {
		return loss
	}
	data, mime, err := inline(media)
	if err != nil {
		return err
	}
	digest := sha256.Sum256([]byte(data))
	p.Turns = append(p.Turns, object{"image": hex.EncodeToString(digest[:]), "mime": mime})
	return nil
}

func evidence(f string, b object) (*proof, error) {
	p := &proof{Paired: map[int]bool{}}
	k := "messages"
	if f == "gemini" {
		k = "contents"
	} else if f == "responses" {
		k = "input"
	}
	if s, ok := b[k].(string); ok && f == "responses" {
		p.Turns = append(p.Turns, object{"role": "user", "text": s})
		return p, nil
	}
	for _, v := range array(b[k]) {
		row := asMap(v)
		switch str(row["type"]) {
		case "function_call":
			if !keys(row, "type name arguments call_id") || str(row["call_id"]) == "" || p.call(str(row["call_id"]), str(row["name"]), row["arguments"]) != nil {
				return nil, loss
			}
			continue
		case "function_call_output":
			if !keys(row, "type output call_id") || p.result(str(row["call_id"]), "", row["output"]) != nil {
				return nil, loss
			}
			continue
		case "", "message":
		default:
			return nil, loss
		}
		role := str(row["role"])
		if role == "model" {
			role = "assistant"
		}
		if role == "tool" {
			if !keys(row, "role name tool_call_id content") || p.result(str(row["tool_call_id"]), str(row["name"]), row["content"]) != nil {
				return nil, loss
			}
			continue
		}
		if !keys(row, "role type content parts tool_calls") || role != "assistant" && role != "user" {
			return nil, loss
		}
		content := row["content"]
		if f == "gemini" {
			content = row["parts"]
		}
		if s, ok := content.(string); ok {
			if s != "" {
				p.Turns = append(p.Turns, object{"role": role, "text": s})
			}
		} else if content != nil {
			if array(content) == nil {
				return nil, loss
			}
			for _, part := range array(content) {
				if err := p.block(role, asMap(part)); err != nil {
					return nil, err
				}
			}
		}
		for _, c := range array(row["tool_calls"]) {
			call := asMap(c)
			fn := asMap(call["function"])
			if role != "assistant" || !keys(call, "id type function") || !keys(fn, "name arguments") || call["type"] != "function" || str(call["id"]) == "" || p.call(str(call["id"]), str(fn["name"]), fn["arguments"]) != nil {
				return nil, loss
			}
		}
	}
	if len(p.Turns) == 0 || len(p.Calls) != len(p.Paired) {
		return nil, loss
	}
	return p, nil
}

func verifyFeatures(src, dst string, b, out object) error {
	decl, err := functions(src, b)
	if err != nil {
		return err
	}
	converted, err := functions(dst, out)
	if err != nil || !reflect.DeepEqual(decl, converted) {
		return loss
	}
	before, err := evidence(src, b)
	if err != nil {
		return err
	}
	after, err := evidence(dst, out)
	if err != nil {
		return err
	}
	// RelayKit inserts an ellipsis in empty assistant tool turns. Discard
	// only a proven insertion, never user-supplied text.
	if dst == "messages" && len(after.Turns) > len(before.Turns) {
		for _, v := range array(out["messages"]) {
			row := asMap(v)
			parts := array(row["content"])
			if row["role"] == "assistant" && len(parts) > 1 && asMap(parts[0])["text"] == "..." && asMap(parts[1])["type"] == "tool_use" {
				row["content"] = parts[1:]
			}
		}
		after, err = evidence(dst, out)
	}
	if err != nil || !reflect.DeepEqual(before.Turns, after.Turns) || len(before.Calls) != len(after.Calls) {
		return loss
	}
	for i, id := range before.Calls {
		if id != "" && id != after.Calls[i] {
			return loss
		}
		if id == "" && after.Calls[i] == "" && dst != "gemini" {
			return loss
		}
	}
	return nil
}
