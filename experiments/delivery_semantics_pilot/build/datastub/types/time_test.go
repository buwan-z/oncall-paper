package types

import (
	"encoding/json"
	"testing"
	"time"

	"gopkg.in/yaml.v2"
)

func TestAPITimeParsesCompatibleFormatsAndNormalizesUTC(t *testing.T) {
	cases := map[string]string{
		"2026-06-18T00:00:00Z":      "2026-06-18 00:00:00.000",
		"2026-06-18T08:00:00+08:00": "2026-06-18 00:00:00.000",
		"2026-06-18 00:00:00.123":   "2026-06-18 00:00:00.123",
		"2026-06-18 00:00:00":       "2026-06-18 00:00:00.000",
	}
	for input, want := range cases {
		got, err := ParseAPITime(input)
		if err != nil {
			t.Fatalf("ParseAPITime(%q): %v", input, err)
		}
		if got.String() != want {
			t.Fatalf("ParseAPITime(%q) = %q, want %q", input, got.String(), want)
		}
	}
}

func TestAPITimeJSONAndYAMLUseDataStubFormat(t *testing.T) {
	value := NewAPITime(time.Date(2026, 6, 18, 0, 0, 0, 999, time.UTC))
	jsonBytes, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	if string(jsonBytes) != `"2026-06-18 00:00:00.000"` {
		t.Fatalf("JSON = %s", jsonBytes)
	}
	yamlBytes, err := yaml.Marshal(struct {
		Value APITime `yaml:"value"`
	}{Value: value})
	if err != nil {
		t.Fatal(err)
	}
	if string(yamlBytes) != "value: \"2026-06-18 00:00:00.000\"\n" {
		t.Fatalf("YAML = %q", yamlBytes)
	}
}
