package main

import (
	"context"
	"fmt"
	"net/http"
	"os"
	"sync"
	"time"

	"github.com/fudan-se/kubeedge/datastub/datastub-server/signal"

	"github.com/fudan-se/kubeedge/datastub/datastub-server/args"
	"github.com/fudan-se/kubeedge/datastub/datastub-server/config"
	"github.com/fudan-se/kubeedge/datastub/datastub-server/consumerconfig"
	"github.com/fudan-se/kubeedge/datastub/datastub-server/handlers"
	"github.com/fudan-se/kubeedge/datastub/datastub-server/kube"

	devicewatcher "github.com/fudan-se/kubeedge/datastub/datastub-server/watcher/device"
	"k8s.io/klog/v2"
)

var (
	Version   string
	BuildTime string
)

func registryServer(config *config.DataStubServerConfig, consumerStore *consumerconfig.Store, ctx context.Context, wg *sync.WaitGroup) {
	defer wg.Done()
	mux := http.NewServeMux()
	mux.HandleFunc("/register_producer_address", func(w http.ResponseWriter, r *http.Request) {
		handlers.RegisterProducer(w, r, config)
	})
	mux.HandleFunc("/get_producer_address", func(w http.ResponseWriter, r *http.Request) {
		handlers.GetProducerForTopic(w, r, config)
	})
	mux.HandleFunc("/producer_registry", func(w http.ResponseWriter, r *http.Request) {
		handlers.GetAllProducers(w, r, config)
	})
	mux.HandleFunc("/get_consumer_subscriptions", func(w http.ResponseWriter, r *http.Request) {
		handlers.GetConsumersForTopic(w, r)
	})
	mux.HandleFunc("/reload_consumer_config", func(w http.ResponseWriter, r *http.Request) {
		handlers.ReloadConsumerConfig(w, r, consumerStore)
	})
	mux.HandleFunc("/consumer_config", func(w http.ResponseWriter, r *http.Request) {
		handlers.GetConsumerConfig(w, r, consumerStore)
	})
	mux.HandleFunc("/consumer_subscriptions", func(w http.ResponseWriter, r *http.Request) {
		handlers.ManageConsumerSubscriptions(w, r, consumerStore)
	})

	server := &http.Server{
		Addr:         config.Address + ":" + fmt.Sprint(config.Port),
		Handler:      mux,
		ReadTimeout:  10 * time.Second,
		WriteTimeout: 10 * time.Second,
		IdleTimeout:  10 * time.Second,
		ErrorLog:     nil,
	}

	go func() {
		<-ctx.Done()
		klog.Infof("Shutting down server...")
		if err := server.Shutdown(context.Background()); err != nil {
			klog.Fatalf("Failed to shutdown server: %v", err)
		}
	}()

	klog.Infof("Starting registration server at %s:%d", config.Address, config.Port)
	if err := server.ListenAndServe(); err != nil {
		if err == http.ErrServerClosed {
			klog.Infof("Server closed")
			return
		}
		klog.Fatalf("Failed to start registration server: %v", err)
		os.Exit(1)
	}
}

func main() {
	klog.InitFlags(nil)
	args.Parse()
	ctx, cancel := context.WithCancel(context.Background())
	signal.SetupSignal(cancel)

	klog.Infof("datastub-server version %s, build time %s", Version, BuildTime)

	kubeConfig, err := kube.KubeConfig()
	if err != nil {
		klog.Fatalf("Failed to get kubeconfig: %v", err)
		os.Exit(1)
	}

	serverConfig, err := config.GetDataStubServerConfig()
	if err != nil {
		klog.Fatalf("Failed to get server config: %v", err)
		os.Exit(1)
	}
	consumerStore, err := consumerconfig.NewStore(kubeConfig, serverConfig)
	if err != nil {
		klog.Fatalf("Failed to create consumer config store: %v", err)
		os.Exit(1)
	}
	if err := consumerStore.LoadInitialDefaults(ctx); err != nil {
		klog.Fatalf("Failed to load consumer defaults: %v", err)
		os.Exit(1)
	}
	wg := &sync.WaitGroup{}
	wg.Add(1)
	go devicewatcher.Start(kubeConfig, ctx, wg)
	wg.Add(1)
	go registryServer(serverConfig, consumerStore, ctx, wg)

	<-ctx.Done()
	wg.Wait()
	klog.Infof("Shutting down datastub-server...")
}
