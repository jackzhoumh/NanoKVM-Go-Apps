package main

import (
	"bytes"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"reflect"
	"strconv"
	"strings"
	"testing"
	"time"
)

// Replace the transport rather than substituting a configurable destination.
type testTransport func(*http.Request) *http.Response

func (f testTransport) RoundTrip(r *http.Request) (*http.Response, error) {
	return f(r), nil
}

func offline(t *testing.T, f testTransport) {
	t.Helper()
	old := client.Transport
	client.Transport = f
	t.Cleanup(func() { client.Transport = old })
}

func replyDocument(code int, doc object) *http.Response {
	b, _ := json.Marshal(doc)
	return &http.Response{
		StatusCode: code, Header: make(http.Header),
		Body: io.NopCloser(bytes.NewReader(b)),
	}
}

func exportSample() lookup {
	return lookup{
		Target: "gemini", Kind: "export", Period: "day", Proof: id(),
		Project: "usage-sample", QueryProject: "job-sample", Location: "EU",
		Table:     "export-sample.costs.gcp_billing_export_v1_AAAAAA_BBBBBB_CCCCCC",
		ServiceID: "AAAA-BBBB-CCCC", MaxBytes: 32 << 20,
	}
}

func exportResult() object {
	return object{
		"jobComplete": true, "totalRows": "1", "totalBytesBilled": "123",
		"rows": []any{object{"f": []any{
			object{"v": "EUR"}, object{"v": "1.75"}, object{"v": "-0.5"}, object{"v": "1"},
		}}},
	}
}

func TestExportWire(t *testing.T) {
	q := exportSample()
	q.Table = strings.Replace(q.Table, "_v1_", "_resource_v1_", 1)
	input := object{
		"target": q.Target, "kind": q.Kind, "proof": q.Proof,
		"project": q.Project, "queryProject": q.QueryProject,
		"table": q.Table, "location": q.Location, "serviceId": q.ServiceID,
		"maxBytes": q.MaxBytes, "period": "month",
	}
	var dry object
	calls := 0
	offline(t, func(r *http.Request) *http.Response {
		calls++
		if r.URL.String() != "https://bigquery.googleapis.com/bigquery/v2/projects/job-sample/queries" ||
			r.Method != "POST" || r.Header.Get("Authorization") != "Bearer "+q.Proof ||
			r.Header.Get("x-goog-api-key") != "" || r.GetBody != nil {
			t.Fatal("unexpected billing destination, authentication or replay")
		}
		var body object
		if json.NewDecoder(r.Body).Decode(&body) != nil ||
			body["location"] != q.Location || body["useLegacySql"] != false ||
			body["parameterMode"] != "NAMED" {
			t.Fatal("invalid request")
		}
		sql := str(body["query"])
		for _, clause := range []string{
			"SELECT currency", "FROM `" + q.Table + "`", "project.id = @project",
			"service.id = @service", "cost_type = 'regular'", "UNNEST(credits)",
			"usage_start_time >=", "usage_start_time <", "GROUP BY currency",
		} {
			if !strings.Contains(sql, clause) {
				t.Fatalf("missing %s", clause)
			}
		}
		values := map[string]string{}
		for _, p := range array(body["queryParameters"]) {
			param := asMap(p)
			values[str(param["name"])] = str(asMap(param["parameterValue"])["value"])
		}
		if values["project"] != q.Project || values["service"] != q.ServiceID ||
			values["fromSec"] == "" || values["toSec"] == "" || len(values) != 4 ||
			strings.Contains(sql, q.Project) || strings.Contains(sql, q.ServiceID) {
			t.Fatal("bad parameter binding")
		}
		switch calls {
		case 1:
			if body["dryRun"] != true {
				t.Fatal("missing preflight")
			}
			dry = body
			return replyDocument(200, object{"totalBytesProcessed": strconv.FormatInt(q.MaxBytes, 10)})
		case 2:
			if body["dryRun"] != false || body["maximumBytesBilled"] != strconv.FormatInt(q.MaxBytes, 10) {
				t.Fatal("missing billing cap")
			}
			delete(body, "maximumBytesBilled")
			body["dryRun"] = true
			if !reflect.DeepEqual(body, dry) {
				t.Fatal("export changed after preflight")
			}
			return replyDocument(200, exportResult())
		default:
			t.Fatal("repeated query")
			return nil
		}
	})
	raw, _ := json.Marshal(input)
	rec := httptest.NewRecorder()
	handle(rec, httptest.NewRequest("POST", "/lookup", bytes.NewReader(raw)))
	var result object
	if calls != 2 || rec.Code != 200 || json.Unmarshal(rec.Body.Bytes(), &result) != nil ||
		len(result) != 8 || result["status"] != float64(200) ||
		result["currency"] != "EUR" || result["cost"] != 1.75 || result["credits"] != -0.5 ||
		result["exported"] != float64(1) || result["billedBytes"] != float64(123) {
		t.Fatal("incorrect billing projection")
	}
	for _, private := range []string{q.Project, q.QueryProject, q.Table, q.Proof, q.ServiceID} {
		if strings.Contains(rec.Body.String(), private) {
			t.Fatal("raw billing identity returned")
		}
	}
}

func TestInvalidExportNeverLeavesHost(t *testing.T) {
	offline(t, func(r *http.Request) *http.Response {
		t.Fatal("invalid query reached transport")
		return nil
	})
	for i, modify := range []func(*lookup){
		func(q *lookup) { q.Target = "chat" },
		func(q *lookup) { q.Kind = "model"; q.Model = "name" },
		func(q *lookup) { q.Period = "any" },
		func(q *lookup) { q.Project = "" },
		func(q *lookup) { q.QueryProject += "/other" },
		func(q *lookup) { q.Table += "` WHERE TRUE" },
		func(q *lookup) { q.Table = "other.dataset.unrelated" },
		func(q *lookup) { q.Table = strings.Replace(q.Table, ".costs.", ".a.b.", 1) },
		func(q *lookup) { q.Location = "" },
		func(q *lookup) { q.ServiceID = "*" },
		func(q *lookup) { q.MaxBytes = 0 },
		func(q *lookup) { q.MaxBytes = 1<<40 + 1 },
		func(q *lookup) { q.Proof += "\n" },
	} {
		q := exportSample()
		modify(&q)
		if got := q.report(t.Context()); got["status"] != 422 {
			t.Errorf("case %d was accepted", i)
		}
	}
}

func TestRejectedExport(t *testing.T) {
	for _, tc := range []struct {
		name        string
		calls, want int
		edit        func(object)
	}{
		{"over cap", 1, 413, func(d object) { d["totalBytesProcessed"] = "33554433" }},
		{"missing estimate", 1, 502, func(d object) { delete(d, "totalBytesProcessed") }},
		{"query error", 1, 502, func(d object) { d["errors"] = []any{object{"message": id()}} }},
		{"unfinished", 2, 502, func(d object) { d["jobComplete"] = false }},
		{"another page", 2, 502, func(d object) { d["pageToken"] = id() }},
		{"mixed currencies", 2, 502, func(d object) { d["totalRows"] = "2" }},
		{"unexpected charge", 2, 502, func(d object) { d["totalBytesBilled"] = "33554433" }},
		{"no records", 2, 204, func(d object) { d["totalRows"] = "0"; delete(d, "rows") }},
		{"bad currency", 2, 502, func(d object) { asMap(array(first(d["rows"])["f"])[0])["v"] = id() }},
		{"bad value", 2, 502, func(d object) { asMap(array(first(d["rows"])["f"])[1])["v"] = "NaN" }},
		{"no credits field", 2, 502, func(d object) { asMap(array(first(d["rows"])["f"])[2])["v"] = nil }},
		{"wrong project", 2, 502, func(d object) { d["jobReference"] = object{"projectId": "other", "location": "EU"} }},
	} {
		t.Run(tc.name, func(t *testing.T) {
			calls := 0
			offline(t, func(*http.Request) *http.Response {
				calls++
				doc := object{"totalBytesProcessed": "100"}
				if calls == 2 {
					doc = exportResult()
				}
				if calls == tc.calls {
					tc.edit(doc)
				}
				return replyDocument(200, doc)
			})
			if got := exportSample().reportAt(t.Context(), time.Unix(3600, 0)); calls != tc.calls || got["status"] != tc.want || len(got) > 2 {
				t.Errorf("calls=%d, status=%v", calls, got["status"])
			}
		})
	}
}

func TestReportProjection(t *testing.T) {
	now := time.Unix(20*86400+3601, 0).UTC()
	refreshed := now.Add(-time.Hour)
	private := id()
	for _, tc := range []struct {
		target, kind string
		document     object
		expected     any
	}{
		{"responses", "cost", object{"data": []any{object{"results": []any{
			object{"amount": object{"currency": "usd", "value": 0.25}, "api_key_id": private},
		}}}}, object{"results": []any{object{"amount": object{"currency": "usd", "value": 0.25}}}}},
		{"chat", "usage", object{"data": []any{object{"results": []any{
			object{"input_tokens": 12, "output_tokens": 6, "user_id": private},
		}}}}, object{"results": []any{object{"input_tokens": float64(12), "output_tokens": float64(6)}}}},
		{"messages", "usage", object{"data_refreshed_at": refreshed.Format(time.RFC3339), "data": []any{
			object{"usage": object{"total_tokens": 18}, "group": object{"user_id": private}},
		}}, object{"usage": object{"total_tokens": float64(18)}}},
		{"messages", "cost", object{"data_refreshed_at": refreshed.Format(time.RFC3339), "data": []any{
			object{"cost": object{"amount": "45", "currency": "USD", "list_amount": "55"}, "group": object{"user_id": private}},
		}}, object{"cost": object{"amount": "45", "currency": "USD"}}},
		{"xai", "usage", object{"timeSeries": []any{
			object{"group": []any{"Prompt text tokens", "1500"}, "dataPoints": []any{object{"values": []any{6}}}, "label": private},
		}}, object{"group": []any{"tokens", "1500"}, "dataPoints": []any{object{"values": []any{float64(6)}}}}},
	} {
		t.Run(tc.target+"-"+tc.kind, func(t *testing.T) {
			q := lookup{Target: tc.target, Kind: tc.kind, Project: "sample", Proof: id()}
			end := now
			offline(t, func(r *http.Request) *http.Response {
				if r.URL.Scheme != "https" || strings.Contains(r.URL.String(), q.Proof) {
					t.Fatal("bad reporting credential placement")
				}
				switch q.Target {
				case "messages":
					end = now.Truncate(time.Hour)
					args := r.URL.Query()
					if args.Has("time_bucket_width") || args.Get("workspace_ids[]") != q.Project ||
						args.Get("ending_at") != end.Format(time.RFC3339) ||
						r.Header.Get("x-api-key") != q.Proof || r.Header.Get("anthropic-beta") == "" {
						t.Fatal("unsafe analytics scope or bucket")
					}
				case "xai":
					if r.URL.Host != "management-api.x.ai" || r.Method != "POST" ||
						r.URL.Path != "/v1/billing/teams/sample/usage" {
						t.Fatal("wrong team scope")
					}
				default:
					if r.URL.Query().Get("project_ids") != q.Project || r.Header.Get("Authorization") != "Bearer "+q.Proof {
						t.Fatal("missing project scope")
					}
				}
				return replyDocument(200, tc.document)
			})
			got := q.reportAt(t.Context(), now)
			if got["status"] != 200 || got["end"] != end.Unix() || !reflect.DeepEqual(first(got["rows"]), tc.expected) {
				t.Fatal("incorrect projection")
			}
			if tc.target == "messages" && got["refreshed"] != refreshed.Unix() {
				t.Fatal("missing provider timestamp")
			}
		})
	}
}

func TestIncompleteReports(t *testing.T) {
	now := time.Unix(20*86400+3601, 0)
	q := lookup{Target: "messages", Kind: "usage", Project: "sample", Proof: id()}
	count := 0
	offline(t, func(r *http.Request) *http.Response {
		count++
		if count > 3 {
			t.Fatal("retried repeated cursor")
		}
		return replyDocument(200, object{
			"data":      []any{object{"usage": object{"total_tokens": 1}}},
			"next_page": []string{"first", "second", "first"}[count-1],
			"has_more":  true,
		})
	})
	if q.reportAt(t.Context(), now.Add(-time.Hour))["status"] != 204 || count != 0 {
		t.Fatal("requested empty hourly range")
	}
	if got := q.reportAt(t.Context(), now); got["status"] != 502 || len(got) != 1 || count != 3 {
		t.Fatal("accepted incomplete report")
	}
	for _, row := range []object{
		{"group": object{"workspace_id": "other"}, "usage": object{"total_tokens": float64(1)}},
		{"usage": object{"total_tokens": -1.0}},
		{"usage": object{"total_tokens": true}},
	} {
		if q.reportRow(row) != nil {
			t.Fatal("accepted untrusted scope or count")
		}
	}
}

func TestProviderErrorRedaction(t *testing.T) {
	for _, status := range []int{307, 401, 403, 429, 503} {
		t.Run(strconv.Itoa(status), func(t *testing.T) {
			calls := 0
			offline(t, func(*http.Request) *http.Response {
				calls++
				r := replyDocument(status, object{"message": id()})
				r.Header.Set("Retry-After", "23")
				r.Header.Set("Location", "https://example.invalid")
				return r
			})
			got := exportSample().reportAt(t.Context(), time.Unix(3600, 0))
			want := status
			if status == 307 {
				want = 502
			}
			if calls != 1 || len(got) != 2 || got["status"] != want || got["retryAfter"] != int64(23) {
				t.Fatal("redirect, retry or upstream error data escaped the host")
			}
		})
	}
}
