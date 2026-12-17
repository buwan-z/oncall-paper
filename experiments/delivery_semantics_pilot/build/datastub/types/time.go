package types

import (
	"encoding/json"
	"fmt"
	"strings"
	"time"
)

// APITimeLayout is the DataStub UTC wire format.  Keep milliseconds even
// when they are zero so callers always receive a stable, millisecond-precise
// timestamp (YYYY-MM-DD HH:mm:ss.xxx).
const APITimeLayout = "2006-01-02 15:04:05.000"

// APITime keeps time.Time semantics internally and uses the DataStub UTC wire format.
type APITime struct {
	time.Time
}

func NewAPITime(value time.Time) APITime {
	return APITime{Time: value.UTC()}
}

func ParseAPITime(value string) (APITime, error) {
	value = strings.TrimSpace(value)
	if value == "" {
		return APITime{}, fmt.Errorf("time value is empty")
	}

	for _, layout := range []string{time.RFC3339Nano, time.RFC3339} {
		parsed, err := time.Parse(layout, value)
		if err == nil {
			return NewAPITime(parsed), nil
		}
	}
	for _, layout := range []string{
		"2006-01-02 15:04:05.000000000",
		"2006-01-02 15:04:05.000000",
		"2006-01-02 15:04:05.000",
		"2006-01-02 15:04:05",
		APITimeLayout,
	} {
		parsed, err := time.ParseInLocation(layout, value, time.UTC)
		if err == nil {
			return NewAPITime(parsed), nil
		}
	}
	return APITime{}, fmt.Errorf("unsupported time format")
}

func (t APITime) String() string {
	if t.IsZero() {
		return ""
	}
	return t.UTC().Format(APITimeLayout)
}

func (t APITime) MarshalJSON() ([]byte, error) {
	if t.IsZero() {
		return []byte("null"), nil
	}
	return json.Marshal(t.String())
}

func (t *APITime) UnmarshalJSON(data []byte) error {
	if string(data) == "null" {
		*t = APITime{}
		return nil
	}
	var value string
	if err := json.Unmarshal(data, &value); err != nil {
		return err
	}
	parsed, err := ParseAPITime(value)
	if err != nil {
		return err
	}
	*t = parsed
	return nil
}

func (t APITime) MarshalYAML() (interface{}, error) {
	if t.IsZero() {
		return "", nil
	}
	return t.String(), nil
}

func (t *APITime) UnmarshalYAML(unmarshal func(interface{}) error) error {
	var value string
	if err := unmarshal(&value); err != nil {
		return err
	}
	if strings.TrimSpace(value) == "" {
		*t = APITime{}
		return nil
	}
	parsed, err := ParseAPITime(value)
	if err != nil {
		return err
	}
	*t = parsed
	return nil
}
