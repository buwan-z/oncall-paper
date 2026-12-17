.PHONY: build
.PHONY: push
.PHONY: bundle-images

REGISTRY ?= privreg.com:8443
PROJECT ?= huajuan6848
IMAGE_PREFIX := $(REGISTRY)/$(PROJECT)

SERVER_VERSION := $(shell cat datastub-server/.version)
IMAGE_TAG ?= $(SERVER_VERSION)
SERVER_IMAGE := $(IMAGE_PREFIX)/fdke-datastub-server:$(IMAGE_TAG)

PRODUCER_VERSION := $(shell cat datastub-producer/.version)
PRODUCER_IMAGE := $(IMAGE_PREFIX)/fdke-datastub-producer:$(IMAGE_TAG)

CONSUMER_VERSION := $(shell cat datastub-consumer/.version)
CONSUMER_IMAGE := $(IMAGE_PREFIX)/fdke-datastub-consumer:$(IMAGE_TAG)

BUNDLE_TAR := .images/datastub-$(IMAGE_TAG).tar

build:
ifeq ($(WHAT),server)
	@echo "building datastub-server"
	@echo "version: $(SERVER_VERSION)"
	@echo "image: $(SERVER_IMAGE)"
	docker build -t $(SERVER_IMAGE) -f datastub-server/Dockerfile .
else ifeq ($(WHAT),producer)
	@echo "building datastub-producer"
	@echo "version: $(PRODUCER_VERSION)"
	@echo "image: $(PRODUCER_IMAGE)"
	docker build -t $(PRODUCER_IMAGE) -f datastub-producer/Dockerfile .
else ifeq ($(WHAT),consumer)
	@echo "building datastub-consumer"
	@echo "version: $(CONSUMER_VERSION)"
	@echo "image: $(CONSUMER_IMAGE)"
	docker build -t $(CONSUMER_IMAGE) -f datastub-consumer/Dockerfile .
else
	@echo "$(WHAT) is not a valid component name"
	@echo "Valid component names are: server, producer, consumer"
	@echo "Please specify a valid component name using the WHAT variable."
endif

push:
ifeq ($(WHAT),server)
	@echo "pushing datastub-server"
	@echo "version: $(SERVER_VERSION)"
	@echo "image: $(SERVER_IMAGE)"
	docker push $(SERVER_IMAGE)
else ifeq ($(WHAT),producer)
	@echo "pushing datastub-producer"
	@echo "version: $(PRODUCER_VERSION)"
	@echo "image: $(PRODUCER_IMAGE)"
	docker push $(PRODUCER_IMAGE)
else ifeq ($(WHAT),consumer)
	@echo "pushing datastub-consumer"
	@echo "version: $(CONSUMER_VERSION)"
	@echo "image: $(CONSUMER_IMAGE)"
	docker push $(CONSUMER_IMAGE)
else
	@echo "$(WHAT) is not a valid component name"
	@echo "Valid component names are: server, producer, consumer"
	@echo "Please specify a valid component name using the WHAT variable."
endif

bundle-images:
	@test "$(SERVER_VERSION)" = "$(PRODUCER_VERSION)" && test "$(SERVER_VERSION)" = "$(CONSUMER_VERSION)" || \
		(echo "server, producer and consumer versions must match" && exit 1)
	@echo "datastub-server version: $(SERVER_VERSION)"
	@echo "datastub-producer version: $(PRODUCER_VERSION)"
	@echo "datastub-consumer version: $(CONSUMER_VERSION)"
	docker image inspect $(SERVER_IMAGE) $(PRODUCER_IMAGE) $(CONSUMER_IMAGE) >/dev/null
	mkdir -p .images
	docker save $(SERVER_IMAGE) $(PRODUCER_IMAGE) $(CONSUMER_IMAGE) -o $(BUNDLE_TAR)
	@echo "offline image bundle: $(BUNDLE_TAR)"
