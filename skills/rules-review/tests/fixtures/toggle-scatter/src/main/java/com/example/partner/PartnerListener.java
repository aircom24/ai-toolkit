package com.example.partner;

import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.kafka.annotation.KafkaListener;

/** Sends queued profile updates to the partner system. */
public class PartnerListener {

    private static final Logger LOG = LoggerFactory.getLogger(PartnerListener.class);

    private final PartnerClient client;

    public PartnerListener(PartnerClient client) {
        this.client = client;
    }

    @KafkaListener(topics = "partner-profile")
    public void onMessage(ConsumerRecord<String, Profile> record) {
        Context ctx = Context.system();
        try {
            client.updateProfile(ctx, record.value());
        } catch (PartnerException e) {
            LOG.error("Partner update failed", e);
            LOG.warn("Failed to publish profile update. Member: {}", record.key(), e);
        }
    }
}
