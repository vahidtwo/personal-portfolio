package app.myinventory

/**
 * One decision per received SMS (pure, unit-tested): what to send to the server, or null.
 *
 * Skipped: one-time-password / code messages and every money-in SMS (plus sign, «واریز», ...).
 * Only a MINUS-signed amount is ever a spend. Accepted when
 *  A) auto-detect finds exactly one minus amount and the SMS has a «مانده» line, or
 *  B) the SMS contains one of the user's keywords AND auto-detect finds exactly one minus amount
 *     (no «مانده» line needed). The keyword list is an extra filter, never a way around the minus rule.
 *  W) the SMS contains one of the user's keywords AND writes «برداشت» directly against one unsigned
 *     amount («برداشت260,000,700»), checked only after A and B find nothing.
 * Amounts are rial / 10 unless the SMS labels them «تومان». The server gets only the toman amount and the
 * masked note.
 */
object SmsDecision {
    enum class Path { AUTO, KEYWORD, WITHDRAW }

    data class Spend(val amountToman: String, val note: String, val path: Path)

    fun decide(body: String, keywords: List<String>): Spend? {
        if (body.isBlank() || SmsParser.isOtp(body) || SmsParser.isMoneyIn(body)) return null
        val toman = autoAmount(body)?.let { it to Path.AUTO }
            ?: keywordAmount(body, keywords)?.let { it to Path.KEYWORD }
            ?: withdrawAmount(body, keywords)?.let { it to Path.WITHDRAW }
            ?: return null
        return Spend(toman.first.toString(), SmsKeywords.cleanNote(body), toman.second)
    }

    private fun autoAmount(body: String): Long? {
        if (!SmsParser.hasBalanceLine(body)) return null
        return SmsParser.autoDetect(body)?.amountToman?.let { -it }
    }

    private fun keywordAmount(body: String, keywords: List<String>): Long? {
        if (!SmsKeywords.matchesAny(body, keywords)) return null
        return SmsParser.autoDetect(body)?.amountToman?.let { -it }
    }

    private fun withdrawAmount(body: String, keywords: List<String>): Long? {
        if (!SmsKeywords.matchesAny(body, keywords)) return null
        return SmsParser.withdrawGluedResult(body)?.amountToman?.let { -it }
    }
}
