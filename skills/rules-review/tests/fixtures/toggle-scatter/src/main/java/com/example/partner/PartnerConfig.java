package com.example.partner;

/** Parameters of the partner profile integration, read from the application configuration. */
public enum PartnerConfig {
    PARTNER_ENROLLMENT_SYNC_ENABLED("true", "Enables profile creation in the partner system on enrollment."),
    PARTNER_MODIFICATION_SYNC_ENABLED("true", "Enables profile and balance updates; members are flagged as not synchronized when it is off."),
    PARTNER_URL("", "Partner web service URL.");

    private final String defaultValue;
    private final String description;

    PartnerConfig(String defaultValue, String description) {
        this.defaultValue = defaultValue;
        this.description = description;
    }

    public boolean booleanValue(Context ctx) {
        return Boolean.parseBoolean(ctx.parameter(name(), defaultValue));
    }

    public String textValue(Context ctx) {
        return ctx.parameter(name(), defaultValue);
    }
}
