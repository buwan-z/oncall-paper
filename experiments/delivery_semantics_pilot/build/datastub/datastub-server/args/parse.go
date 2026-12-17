package args

import (
	"flag"
)

var (
	// ConfigFile is the path to the configuration file
	// for the producer registry server
	ConfigFile string
)

func Parse() {
	flag.StringVar(&ConfigFile, "config", "config.yaml", "Path to the configuration file for the producer registry server")
	flag.Parse()
}
