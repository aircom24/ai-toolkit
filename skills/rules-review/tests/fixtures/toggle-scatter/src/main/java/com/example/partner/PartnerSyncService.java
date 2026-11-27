package com.example.partner;

import org.springframework.kafka.core.KafkaTemplate;

/** Decides when member data goes to the partner system and puts profile updates on the partner topic. */
public class PartnerSyncService {

    private final PartnerClient client;
    private final KafkaTemplate<String, Profile> kafkaTemplate;

    public PartnerSyncService(PartnerClient client, KafkaTemplate<String, Profile> kafkaTemplate) {
        this.client = client;
        this.kafkaTemplate = kafkaTemplate;
    }

    public void onEnrollment(Context ctx, Member member) throws PartnerException {
        if (!client.isEnrollmentEnabled(ctx)) {
            return;
        }
        client.createProfile(ctx, Profile.of(member));
    }

    public void onProfileModified(Context ctx, Member member) {
        sendMessage(Profile.of(member));
        member.setPartnerSynchronized(false);
    }

    public void onBalanceChanged(Context ctx, Member member) {
        if (client.isUrlSet(ctx)) {
            sendMessage(Profile.of(member));
            member.setPartnerSynchronized(false);
        }
    }

    public void onLoginResync(Context ctx, Member member) {
        if (client.isUrlSet(ctx) && !member.isPartnerSynchronized()) {
            sendMessage(Profile.of(member));
        }
    }

    private void sendMessage(Profile profile) {
        kafkaTemplate.send("partner-profile", profile.memberId(), profile);
    }
}
