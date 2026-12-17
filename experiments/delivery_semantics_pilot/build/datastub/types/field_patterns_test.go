package types

import "testing"

func TestSelectDeviceFieldsGlobAndExclusion(t *testing.T) {
	values := map[string]interface{}{
		"gnss_lat":       1,
		"gnss_lon":       2,
		"gnss_debug_raw": 3,
		"gyro_heading":   4,
	}
	got, err := SelectDeviceFields(values, []string{"gnss_*", "!gnss_debug_*"})
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 2 || got["gnss_lat"] != 1 || got["gnss_lon"] != 2 {
		t.Fatalf("unexpected selected fields: %#v", got)
	}
}

func TestSelectDeviceFieldsOnlyExclusionsImpliesAll(t *testing.T) {
	values := map[string]interface{}{"keep": 1, "debug_one": 2}
	got, err := SelectDeviceFields(values, []string{"!debug_*"})
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 1 || got["keep"] != 1 {
		t.Fatalf("unexpected selected fields: %#v", got)
	}
}

func TestSelectDeviceFieldsCombinesIncludesAndReturnsEmptyWhenNoFieldMatches(t *testing.T) {
	values := map[string]interface{}{"gnss_lat": 1, "gyro_heading": 2, "debug_value": 3}
	got, err := SelectDeviceFields(values, []string{"gnss_*", "gyro_*", "!debug_*"})
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 2 || got["gnss_lat"] != 1 || got["gyro_heading"] != 2 {
		t.Fatalf("unexpected combined result: %#v", got)
	}
	empty, err := SelectDeviceFields(values, []string{"camera_*"})
	if err != nil {
		t.Fatal(err)
	}
	if len(empty) != 0 {
		t.Fatalf("no-match result = %#v, want empty", empty)
	}
}

func TestSelectDeviceFieldsSupportsStarPrefixSuffixAndContains(t *testing.T) {
	values := map[string]interface{}{"gnss_lat": 1, "engine_status": 2, "water_temperature_c": 3, "gyro": 4}
	cases := []struct {
		pattern string
		want    string
	}{
		{pattern: "gnss_*", want: "gnss_lat"},
		{pattern: "*_status", want: "engine_status"},
		{pattern: "*temperature*", want: "water_temperature_c"},
	}
	for _, testCase := range cases {
		got, err := SelectDeviceFields(values, []string{testCase.pattern})
		if err != nil {
			t.Fatal(err)
		}
		if len(got) != 1 || got[testCase.want] == nil {
			t.Fatalf("pattern %q selected %#v", testCase.pattern, got)
		}
	}
}

func TestValidateDeviceFieldPatternsRejectsUnsupportedSyntax(t *testing.T) {
	for _, fields := range [][]string{{"!"}, {"sensor_?"}, {"sensor_[ab]"}, {"sensor_]"}} {
		if err := ValidateDeviceFieldPatterns(fields); err == nil {
			t.Fatalf("ValidateDeviceFieldPatterns(%#v) returned nil", fields)
		}
	}
}

func TestSelectDeviceFieldsIsCaseSensitive(t *testing.T) {
	got, err := SelectDeviceFields(map[string]interface{}{"GNSS_lat": 1}, []string{"gnss_*"})
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 0 {
		t.Fatalf("case-sensitive match returned %#v", got)
	}
}
