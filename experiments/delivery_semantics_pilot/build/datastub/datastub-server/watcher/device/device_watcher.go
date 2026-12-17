package device

import (
	"context"
	"os"
	"sync"
	"time"

	reg "github.com/fudan-se/kubeedge/datastub/datastub-server/registry"
	"github.com/fudan-se/kubeedge/datastub/pkg/apis/device/v1beta1"
	clientset "github.com/fudan-se/kubeedge/datastub/pkg/generated/clientset/versioned"
	informers "github.com/fudan-se/kubeedge/datastub/pkg/generated/informers/externalversions"
	"k8s.io/client-go/rest"
	"k8s.io/klog/v2"
)

func Start(config *rest.Config, ctx context.Context, wg *sync.WaitGroup) {
	defer wg.Done()
	clientSet, err := clientset.NewForConfig(config)
	if err != nil {
		klog.Fatalf("Failed to create clientset: %v", err)
		os.Exit(1)
	}

	watcher := NewDeviceWatcher(clientSet)
	klog.Infof("Starting device watcher")
	go watcher.Start(ctx)
	<-ctx.Done()
	klog.Infof("Device watcher stopped")
}

type DeviceWatcher struct {
	clientSet clientset.Interface
}

func (w *DeviceWatcher) OnAdd(obj interface{}, isInInitialList bool) {

}

func (w *DeviceWatcher) OnUpdate(oldObj, newObj interface{}) {

}

func (w *DeviceWatcher) OnDelete(obj interface{}) {
	device, ok := obj.(*v1beta1.Device)
	if !ok {
		return
	}
	klog.V(4).Infof("device %s deleted, unregistering producers", device.Name)
	reg.UnregisterProducer(device.Name)
}

func (w *DeviceWatcher) Start(ctx context.Context) {
	customInformerFactory := informers.NewSharedInformerFactory(w.clientSet, 30*time.Second)
	_, err := customInformerFactory.Devices().V1beta1().Devices().Informer().AddEventHandler(w)
	if err != nil {
		klog.Fatalf("devivce watcher failed to add event handler: %v", err)
		os.Exit(1)
	}
	customInformerFactory.Start(ctx.Done())
	<-ctx.Done()
}

var (
	once    sync.Once
	watcher *DeviceWatcher
)

func NewDeviceWatcher(clientSet clientset.Interface) *DeviceWatcher {
	once.Do(func() {
		watcher = &DeviceWatcher{
			clientSet: clientSet,
		}
	})
	return watcher
}
