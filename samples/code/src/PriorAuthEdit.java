package claims.edits;

/** Authorization edits that run at claim time. */
public class PriorAuthEdit {

    private final Db db = Db.readOnly();

    /** SOP-PA-003: no authorization on file means CARC 197. */
    public Decision requirePriorAuth(Claim claim) {
        if (!needsAuth(claim.cpt())) {
            return Decision.pay();
        }
        String authId = db.one(
            "SELECT AUTH_ID FROM UM_AUTH "
                + "WHERE MEMBER_ID = ? AND CPT = ? AND ? BETWEEN EFF_DT AND EXP_DT",
            claim.memberId(), claim.cpt(), claim.serviceDate());
        if (authId == null) {
            return Decision.deny("197");
        }
        return Decision.pay();
    }

    private boolean needsAuth(String cpt) {
        return db.exists("SELECT CPT FROM UM_AUTH_RULE WHERE CPT = ?", cpt);
    }

    // Added for a vendor go-live.
    public Decision requireReferringProvider(Claim claim) {
        if (claim.referringNpi() == null) {
            return Decision.deny("16");
        }
        return Decision.pay();
    }
}
