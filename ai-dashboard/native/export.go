package main

import (
	"bytes"
	"context"
	"encoding/json"
	"math"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"
)

const (
	projectPattern = "[a-z][a-z0-9-]{4,28}[a-z0-9]"
	queryRoot      = "https://bigquery.googleapis.com/bigquery/v2/projects/"
)

var (
	projectID = regexp.MustCompile("^" + projectPattern + "$")
	tableID   = regexp.MustCompile("^gcp_billing_export_(resource_)?v1_[A-Z0-9]{6}([-_][A-Z0-9]{6}){2}$")
	datasetID = regexp.MustCompile("^[A-Za-z0-9_]+$")
	serviceID = regexp.MustCompile("^[A-Z0-9]{4}(-[A-Z0-9]{4}){2}$")
	regionID  = regexp.MustCompile("^[A-Za-z][A-Za-z0-9-]{0,62}$")
	currency  = regexp.MustCompile("^[A-Z]{3}$")
	bearer    = regexp.MustCompile("^[A-Za-z0-9._~+/-]+=*$")
)

// BigQuery parameters cannot stand for identifiers. Only the canonical path
// of an existing standard or detailed Cloud Billing export may enter FROM.
func (q lookup) validExport() bool {
	path := strings.SplitN(q.Table, ".", 3)
	return q.Target == "gemini" && q.Kind == "export" &&
		len(q.Proof) <= 4096 && bearer.MatchString(q.Proof) &&
		projectID.MatchString(q.Project) && projectID.MatchString(q.QueryProject) &&
		len(path) == 3 && projectID.MatchString(path[0]) &&
		len(path[1]) <= 1024 && datasetID.MatchString(path[1]) && tableID.MatchString(path[2]) &&
		regionID.MatchString(q.Location) && serviceID.MatchString(q.ServiceID) &&
		q.MaxBytes > 0 && q.MaxBytes <= 1<<40
}

func parameter(name, kind, value string) object {
	return object{
		"name":           name,
		"parameterType":  object{"type": kind},
		"parameterValue": object{"value": value},
	}
}

// Aggregate credit arrays per line to avoid multiplying the regular cost.
// A usage window is independent of invoice month. Never convert currencies.
func (q lookup) exportQuery(start, end int64) object {
	sql := "SELECT currency, IF(COUNT(cost) = COUNT(*), SUM(CAST(cost AS NUMERIC)), NULL) AS cost, " +
		"SUM(IFNULL((SELECT SUM(CAST(c.amount AS NUMERIC)) FROM UNNEST(credits) AS c), 0)) AS credits, " +
		"UNIX_SECONDS(MAX(export_time)) AS exported FROM `" + q.Table + "` " +
		"WHERE project.id = @project AND service.id = @service AND cost_type = 'regular' " +
		"AND usage_start_time >= TIMESTAMP_SECONDS(@fromSec) " +
		"AND usage_start_time < TIMESTAMP_SECONDS(@toSec) GROUP BY currency"
	return object{
		"query":         sql,
		"location":      q.Location,
		"useLegacySql":  false,
		"maxResults":    2,
		"timeoutMs":     10000,
		"jobTimeoutMs":  "15000",
		"parameterMode": "NAMED",
		"queryParameters": []object{
			parameter("project", "STRING", q.Project),
			parameter("service", "STRING", q.ServiceID),
			parameter("fromSec", "INT64", strconv.FormatInt(start, 10)),
			parameter("toSec", "INT64", strconv.FormatInt(end, 10)),
		},
	}
}

func (q lookup) runQuery(ctx context.Context, body object) (object, object) {
	bad := object{"status": 502}
	payload, err := json.Marshal(body)
	if err != nil {
		return nil, bad
	}
	endpoint := queryRoot + q.QueryProject + "/queries"
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, endpoint, bytes.NewReader(payload))
	if err != nil {
		return nil, bad
	}
	req.Header.Set("Authorization", "Bearer "+q.Proof)
	req.Header.Set("Content-Type", "application/json")
	req.GetBody = nil
	doc, failure := readReport(req, 64<<10)
	if failure != nil {
		return nil, failure
	}
	if doc["error"] != nil || doc["errors"] != nil && (array(doc["errors"]) == nil || len(array(doc["errors"])) != 0) ||
		doc["statementType"] != nil && doc["statementType"] != "SELECT" ||
		doc["pageToken"] != nil && doc["pageToken"] != "" {
		return nil, bad
	}
	if ref := asMap(doc["jobReference"]); ref != nil {
		if ref["projectId"] != q.QueryProject || !strings.EqualFold(str(ref["location"]), q.Location) {
			return nil, bad
		}
	}
	if doc["location"] != nil && !strings.EqualFold(str(doc["location"]), q.Location) {
		return nil, bad
	}
	return doc, nil
}

// A rejected estimate never becomes an execution. The server enforces the
// same ceiling if costs change between the estimate and the one actual job.
func (q lookup) exportReport(ctx context.Context, day, now time.Time) object {
	if !q.validExport() {
		return object{"status": 422}
	}
	if !day.Before(now) {
		return object{"status": 204}
	}
	ctx, cancel := context.WithTimeout(ctx, 25*time.Second)
	defer cancel()
	body := q.exportQuery(day.Unix(), now.Unix())
	body["dryRun"] = true
	estimate, failure := q.runQuery(ctx, body)
	if failure != nil {
		return failure
	}
	bad := object{"status": 502}
	n, err := strconv.ParseUint(str(estimate["totalBytesProcessed"]), 10, 63)
	if err != nil || estimate["jobComplete"] != nil && estimate["jobComplete"] != true {
		return bad
	}
	if n > uint64(q.MaxBytes) {
		return object{"status": 413}
	}
	body["dryRun"] = false
	body["maximumBytesBilled"] = strconv.FormatInt(q.MaxBytes, 10)
	doc, failure := q.runQuery(ctx, body)
	if failure != nil {
		return failure
	}
	billed, err := strconv.ParseUint(str(doc["totalBytesBilled"]), 10, 63)
	if err != nil || billed > uint64(q.MaxBytes) || doc["jobComplete"] != true {
		return bad
	}
	rows := array(doc["rows"])
	if doc["totalRows"] == "0" && len(rows) == 0 && (doc["rows"] == nil || rows != nil) {
		return object{"status": 204, "billedBytes": billed}
	}
	if doc["totalRows"] != "1" || len(rows) != 1 {
		return bad
	}
	fields := array(asMap(rows[0])["f"])
	if len(fields) != 4 {
		return bad
	}
	value := func(i int) string { return str(asMap(fields[i])["v"]) }
	cost, err := strconv.ParseFloat(value(1), 64)
	if err != nil || math.IsNaN(cost) || math.IsInf(cost, 0) {
		return bad
	}
	credits, err := strconv.ParseFloat(value(2), 64)
	if err != nil || math.IsNaN(credits) || math.IsInf(credits, 0) {
		return bad
	}
	exported, err := strconv.ParseInt(value(3), 10, 64)
	if err != nil || exported <= 0 || exported > time.Now().Unix() || !currency.MatchString(value(0)) {
		return bad
	}
	return object{
		"status": 200, "start": day.Unix(), "end": now.Unix(), "exported": exported,
		"currency": value(0), "cost": cost, "credits": credits, "billedBytes": billed,
	}
}
