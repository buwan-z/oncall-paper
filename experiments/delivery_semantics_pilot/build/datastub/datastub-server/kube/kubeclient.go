package kube

import (
	"flag"
	"path/filepath"

	"k8s.io/client-go/rest"
	"k8s.io/client-go/tools/clientcmd"
	"k8s.io/client-go/util/homedir"
	"k8s.io/klog/v2"
)

// KubeConfig from flags
func KubeConfig() (*rest.Config, error) {
	// 如果有传入kubeconfig参数，则使用传入的kubeconfig文件
	// 如果没有传入kubeconfig参数，则看看$HOME/.kube/config文件是否存在，如果存在则使用该文件
	// 如果都没有，则使用in-cluster配置，即pod内部的配置
	var kubeconfig *string
	if home := homedir.HomeDir(); home != "" {
		kubeconfig = flag.String("kubeconfig", filepath.Join(home, ".kube", "config"), "(optional) absolute path to the kubeconfig file")
	} else {
		kubeconfig = flag.String("kubeconfig", "", "absolute path to the kubeconfig file")
	}
	flag.Parse()

	// 读取kubeconfig文件成功
	conf, err := clientcmd.BuildConfigFromFlags("", *kubeconfig)
	if err == nil {
		return conf, nil
	}

	// 读取kubeconfig文件失败，使用in-cluster配置
	msg := `Failed to read kubeconfig file, assuming you are running datastub-server in cluster.
	If you are really running datastub-server in cluster, safely ignore this warning.
	Otherwise, please specify kubeconfig file with --kubeconfig flag, or put kubeconfig file in $HOME/.kube/config`

	klog.Warning(msg)
	return rest.InClusterConfig()
}
