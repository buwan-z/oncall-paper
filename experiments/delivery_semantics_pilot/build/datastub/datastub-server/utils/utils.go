package utils

import "net/url"

// FilterItems keep all items from the slice that satisfy the condition.
func FilterItems[T any](slice []T, condition func(T) bool) []T {
	result := make([]T, 0, len(slice)) // 创建一个新的切片
	for _, item := range slice {
		if condition(item) {
			result = append(result, item) // 只保留不满足条件的项
		}
	}
	return result
}

// Contains checks if the slice contains the item.
func Contains[T comparable](slice []T, item T) bool {
	for _, v := range slice {
		if v == item {
			return true
		}
	}
	return false
}

type QueryStringParam struct {
	Key    string
	Value  string
	Exists bool
}

type ParsedQueryString map[string]QueryStringParam

func (p ParsedQueryString) String() string {
	result := ""
	for key, param := range p {
		if param.Exists {
			result += key + "=" + param.Value + "&"
		}
	}
	if len(result) > 0 {
		result = result[:len(result)-1] // 去掉最后一个 &
	}
	return result
}

func ParseQueryString(url *url.URL, interested_keys []string) ParsedQueryString {
	query := url.Query()
	result := make(map[string]QueryStringParam)

	for _, key := range interested_keys {
		if value, exists := query[key]; exists {
			result[key] = QueryStringParam{
				Key:    key,
				Value:  value[0],
				Exists: true,
			}
		} else {
			result[key] = QueryStringParam{
				Key:    key,
				Value:  "",
				Exists: false,
			}
		}
	}

	return result
}
