package types

import (
	"fmt"
	"strings"
)

func NormalizeDeviceFields(fields []string) []string {
	seen := make(map[string]struct{}, len(fields))
	result := make([]string, 0, len(fields))
	for _, field := range fields {
		value := strings.TrimSpace(field)
		if value == "" {
			continue
		}
		if _, ok := seen[value]; ok {
			continue
		}
		seen[value] = struct{}{}
		result = append(result, value)
	}
	return result
}

func ValidateDeviceFieldPatterns(fields []string) error {
	for _, field := range NormalizeDeviceFields(fields) {
		pattern := field
		if strings.HasPrefix(pattern, "!") {
			pattern = strings.TrimPrefix(pattern, "!")
			if pattern == "" {
				return fmt.Errorf("device_fields exclusion pattern cannot be empty")
			}
		}
		if strings.ContainsAny(pattern, "?[]") {
			return fmt.Errorf("unsupported device_fields pattern %q: only * is supported", field)
		}
	}
	return nil
}

// SelectDeviceFields applies the union of include patterns followed by all exclusions.
// If only exclusions are configured, all fields are included before exclusion.
func SelectDeviceFields(values map[string]interface{}, fields []string) (map[string]interface{}, error) {
	patterns := NormalizeDeviceFields(fields)
	if err := ValidateDeviceFieldPatterns(patterns); err != nil {
		return nil, err
	}

	includes := make([]string, 0, len(patterns))
	excludes := make([]string, 0, len(patterns))
	for _, pattern := range patterns {
		if strings.HasPrefix(pattern, "!") {
			excludes = append(excludes, strings.TrimPrefix(pattern, "!"))
		} else {
			includes = append(includes, pattern)
		}
	}
	if len(includes) == 0 {
		includes = append(includes, "*")
	}

	selected := make(map[string]interface{})
	for key, value := range values {
		if !matchesAny(key, includes) || matchesAny(key, excludes) {
			continue
		}
		selected[key] = value
	}
	return selected, nil
}

func matchesAny(value string, patterns []string) bool {
	for _, pattern := range patterns {
		if matchStar(pattern, value) {
			return true
		}
	}
	return false
}

// matchStar performs a case-sensitive match where only '*' has wildcard meaning.
func matchStar(pattern, value string) bool {
	patternIndex, valueIndex := 0, 0
	starIndex, valueAfterStar := -1, 0
	for valueIndex < len(value) {
		if patternIndex < len(pattern) && pattern[patternIndex] == value[valueIndex] {
			patternIndex++
			valueIndex++
			continue
		}
		if patternIndex < len(pattern) && pattern[patternIndex] == '*' {
			starIndex = patternIndex
			patternIndex++
			valueAfterStar = valueIndex
			continue
		}
		if starIndex < 0 {
			return false
		}
		patternIndex = starIndex + 1
		valueAfterStar++
		valueIndex = valueAfterStar
	}
	for patternIndex < len(pattern) && pattern[patternIndex] == '*' {
		patternIndex++
	}
	return patternIndex == len(pattern)
}
