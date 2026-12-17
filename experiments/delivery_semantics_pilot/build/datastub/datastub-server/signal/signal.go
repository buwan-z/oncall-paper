package signal

import (
	"context"
	"os"
	"os/signal"
	"syscall"

	"k8s.io/klog/v2"
)

func SetupSignal(cancel context.CancelFunc) {
	// Setup signal handling
	signalChan := make(chan os.Signal, 1)
	signal.Notify(signalChan, syscall.SIGINT, syscall.SIGTERM)

	go func() {
		<-signalChan
		klog.Info("Received shutdown signal, shutting down...")
		cancel()
	}()
}
