package handlers

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"

	"github.com/fudan-se/kubeedge/datastub/datastub-server/consumerconfig"
	reg "github.com/fudan-se/kubeedge/datastub/datastub-server/registry"
	"github.com/fudan-se/kubeedge/datastub/types"
	k8serrors "k8s.io/apimachinery/pkg/api/errors"
)

type ConsumerAPIResponse struct {
	Success bool   `json:"success"`
	Message string `json:"message"`
	Error   string `json:"error,omitempty"`
}

// Get consumer subscription policies by app_id or by device_name and device_topic.
func GetConsumersForTopic(w http.ResponseWriter, r *http.Request) {
	if err := rejectUnsupportedQuery(r, map[string]struct{}{
		"app_id":       {},
		"device_name":  {},
		"device_topic": {},
	}); err != nil {
		writeConsumerError(w, err)
		return
	}

	appID := r.URL.Query().Get("app_id")
	deviceName := r.URL.Query().Get("device_name")
	deviceTopic := r.URL.Query().Get("device_topic")
	w.Header().Set("Content-Type", "application/json")

	if appID != "" {
		if deviceName != "" || deviceTopic != "" {
			writeConsumerError(w, consumerconfig.NewHTTPError(http.StatusBadRequest, "app_id cannot be combined with device_name or device_topic"))
			return
		}
		json.NewEncoder(w).Encode(reg.GetConsumersByAppID(appID))
		return
	}
	if deviceName == "" || deviceTopic == "" {
		writeConsumerError(w, consumerconfig.NewHTTPError(http.StatusBadRequest, "app_id or device_name/device_topic is required"))
		return
	}
	subs := reg.GetConsumers(deviceName, deviceTopic)

	json.NewEncoder(w).Encode(subs)
}

func ReloadConsumerConfig(w http.ResponseWriter, r *http.Request, store *consumerconfig.Store) {
	if r.Method != http.MethodPost {
		http.Error(w, "Method Not Allowed", http.StatusMethodNotAllowed)
		return
	}
	resp, err := store.Reload(r.Context())
	writeStoreResponse(w, resp, err)
}

func GetConsumerConfig(w http.ResponseWriter, r *http.Request, store *consumerconfig.Store) {
	if r.Method != http.MethodGet {
		http.Error(w, "Method Not Allowed", http.StatusMethodNotAllowed)
		return
	}
	if err := rejectUnsupportedQuery(r, map[string]struct{}{}); err != nil {
		writeConsumerError(w, err)
		return
	}
	resp, err := store.Get(r.Context())
	writeStoreResponse(w, resp, err)
}

func ManageConsumerSubscriptions(w http.ResponseWriter, r *http.Request, store *consumerconfig.Store) {
	switch r.Method {
	case http.MethodPost:
		if err := rejectUnsupportedQuery(r, map[string]struct{}{}); err != nil {
			writeConsumerError(w, err)
			return
		}
		sub, err := decodeSubscription(r)
		if err != nil {
			writeConsumerError(w, err)
			return
		}
		resp, err := store.Create(r.Context(), sub)
		writeStoreResponseWithStatus(w, http.StatusCreated, resp, err)
	case http.MethodPut:
		key, err := subscriptionKeyFromQuery(r)
		if err != nil {
			writeConsumerError(w, err)
			return
		}
		sub, err := decodeSubscription(r)
		if err != nil {
			writeConsumerError(w, err)
			return
		}
		resp, err := store.Update(r.Context(), key, sub)
		writeStoreResponse(w, resp, err)
	case http.MethodDelete:
		key, err := subscriptionKeyFromQuery(r)
		if err != nil {
			writeConsumerError(w, err)
			return
		}
		resp, err := store.Delete(r.Context(), key)
		writeStoreResponse(w, resp, err)
	default:
		http.Error(w, "Method Not Allowed", http.StatusMethodNotAllowed)
	}
}

func decodeSubscription(r *http.Request) (types.ConsumerSubscription, error) {
	defer r.Body.Close()
	decoder := json.NewDecoder(io.LimitReader(r.Body, 1<<20))
	decoder.DisallowUnknownFields()
	var input struct {
		DeviceName      string          `json:"device_name"`
		DeviceTopic     string          `json:"device_topic"`
		AppID           string          `json:"app_id"`
		DataMode        string          `json:"data_mode"`
		DeviceFields    []string        `json:"device_fields"`
		ConfigUpdatedAt json.RawMessage `json:"config_updated_at"`
	}
	if err := decoder.Decode(&input); err != nil {
		return types.ConsumerSubscription{}, consumerconfig.NewHTTPError(http.StatusBadRequest, fmt.Sprintf("decode subscription: %v", err))
	}
	if err := decoder.Decode(&struct{}{}); err != io.EOF {
		return types.ConsumerSubscription{}, consumerconfig.NewHTTPError(http.StatusBadRequest, "request body must contain one JSON object")
	}
	return types.ConsumerSubscription{
		DeviceName: input.DeviceName, DeviceTopic: input.DeviceTopic, AppID: input.AppID,
		DataMode: input.DataMode, DeviceFields: input.DeviceFields,
	}, nil
}

func subscriptionKeyFromQuery(r *http.Request) (consumerconfig.SubscriptionKey, error) {
	if err := rejectUnsupportedQuery(r, map[string]struct{}{
		"app_id": {}, "device_name": {}, "device_topic": {},
	}); err != nil {
		return consumerconfig.SubscriptionKey{}, err
	}
	key := consumerconfig.SubscriptionKey{
		AppID:       strings.TrimSpace(r.URL.Query().Get("app_id")),
		DeviceName:  strings.TrimSpace(r.URL.Query().Get("device_name")),
		DeviceTopic: strings.TrimSpace(r.URL.Query().Get("device_topic")),
	}
	if key.AppID == "" || key.DeviceName == "" || key.DeviceTopic == "" {
		return key, consumerconfig.NewHTTPError(http.StatusBadRequest, "app_id, device_name and device_topic are required")
	}
	return key, nil
}

func writeStoreResponse(w http.ResponseWriter, resp interface{}, err error) {
	writeStoreResponseWithStatus(w, http.StatusOK, resp, err)
}

func writeStoreResponseWithStatus(w http.ResponseWriter, status int, resp interface{}, err error) {
	if err != nil {
		writeConsumerError(w, err)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	json.NewEncoder(w).Encode(resp)
}

func writeConsumerError(w http.ResponseWriter, err error) {
	w.Header().Set("Content-Type", "application/json")
	status := http.StatusInternalServerError
	var httpErr *consumerconfig.HTTPError
	if errors.As(err, &httpErr) {
		status = httpErr.StatusCode
	} else if k8serrors.IsConflict(err) {
		status = http.StatusConflict
	} else if k8serrors.IsForbidden(err) {
		status = http.StatusForbidden
	} else if k8serrors.IsNotFound(err) {
		status = http.StatusNotFound
	}
	w.WriteHeader(status)
	json.NewEncoder(w).Encode(ConsumerAPIResponse{Success: false, Message: "Failed", Error: err.Error()})
}

func rejectUnsupportedQuery(r *http.Request, allowed map[string]struct{}) error {
	for key := range r.URL.Query() {
		if _, ok := allowed[key]; !ok {
			return consumerconfig.NewHTTPError(http.StatusBadRequest, fmt.Sprintf("unsupported query parameter: %s", key))
		}
	}
	return nil
}
