package config

import "testing"

func TestValidateConsumerDefaultsVersions(t *testing.T) {
	for _, version := range []int{0, 1, 2} {
		conf := DataStubServerConfig{Address: "0.0.0.0", Port: 7141, ProducerTTL: "5m"}
		conf.ConsumerDefaults.Version = version
		if err := conf.Validate(); err != nil {
			t.Fatalf("version %d returned error: %v", version, err)
		}
		if version == 0 && conf.ConsumerDefaults.Version != 1 {
			t.Fatalf("version 0 defaulted to %d, want 1", conf.ConsumerDefaults.Version)
		}
	}

	conf := DataStubServerConfig{Address: "0.0.0.0", Port: 7141, ProducerTTL: "5m"}
	conf.ConsumerDefaults.Version = 3
	if err := conf.Validate(); err == nil {
		t.Fatal("unsupported version returned nil error")
	}
}
