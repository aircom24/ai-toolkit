package com.example.partner;

/** SOAP transport to the partner system. */
public class PartnerClient {

    public boolean isUrlSet(Context ctx) {
        return !PartnerConfig.PARTNER_URL.textValue(ctx).isBlank();
    }

    public boolean isEnrollmentEnabled(Context ctx) {
        return PartnerConfig.PARTNER_ENROLLMENT_SYNC_ENABLED.booleanValue(ctx);
    }

    public boolean isModificationEnabled(Context ctx) {
        return PartnerConfig.PARTNER_MODIFICATION_SYNC_ENABLED.booleanValue(ctx);
    }

    public void createProfile(Context ctx, Profile profile) throws PartnerException {
        if (!isUrlSet(ctx)) {
            throw new PartnerException("PARTNER_URL_NOT_SET");
        }
        send(ctx, "create", profile);
    }

    public void updateProfile(Context ctx, Profile profile) throws PartnerException {
        if (!isModificationEnabled(ctx)) {
            throw new PartnerException("PARTNER_INTEGRATION_DISABLED");
        }
        if (!isUrlSet(ctx)) {
            throw new PartnerException("PARTNER_URL_NOT_SET");
        }
        send(ctx, "update", profile);
    }

    private void send(Context ctx, String operation, Profile profile) {
        // SOAP call omitted in the fixture
    }
}
