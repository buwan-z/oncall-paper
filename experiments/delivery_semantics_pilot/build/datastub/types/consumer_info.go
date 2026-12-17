package types

const (
	DataModeFiltered    = "filtered"
	DataModeRaw         = "raw"
	DataModeFilteredRaw = "filtered+raw"
)

type ConsumerSubscription struct {
	DeviceName      string   `json:"device_name" yaml:"device_name"`
	DeviceTopic     string   `json:"device_topic" yaml:"device_topic"`
	AppID           string   `json:"app_id" yaml:"app_id"`
	DataMode        string   `json:"data_mode" yaml:"data_mode"`
	DeviceFields    []string `json:"device_fields,omitempty" yaml:"device_fields,omitempty"`
	ConfigUpdatedAt APITime  `json:"config_updated_at,omitempty" yaml:"config_updated_at,omitempty"`
}

type ConsumerDefaultsConfig struct {
	Version       int                    `json:"version" yaml:"version"`
	Subscriptions []ConsumerSubscription `json:"subscriptions" yaml:"subscriptions"`
}

func (s ConsumerSubscription) EffectiveDataMode() string {
	if s.DataMode == "" {
		return DataModeFiltered
	}
	return s.DataMode
}
