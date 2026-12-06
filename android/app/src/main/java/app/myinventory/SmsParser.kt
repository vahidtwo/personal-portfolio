package app.myinventory

/**
 * Pure bank-SMS parsing (no Android APIs, unit-tested on the JVM).
 *
 * Auto-detect: after normalizing, the withdrawal is the one number with a minus sign directly
 * before or after it. The number after «مانده»/«موجودی» is the balance, never the amount.
 * SMS amounts are in rial; results are in toman (rial / 10, rounded down).
 * Only a number with a minus sign is a spend, with one narrow exception: «برداشت» written
 * directly against its amount (e.g. «برداشت260,000,700», see [withdrawGlued]). Money in (a plus sign next to a
 * number, or «واریز», «افزایش», «بستانکار», «انتقال به حساب شما») is never a spend: see [isMoneyIn].
 */
object SmsParser {
    /** [amountToman] is negative (money out). [balanceToman] is null when the SMS has none. */
    data class Result(val amountToman: Long, val balanceToman: Long?)

    private const val BALANCE_WORDS = "مانده|موجودی"
    private val SPACES = Regex("[ \\t\\u00A0\\u2000-\\u200B\\u202F\\u205F\\u3000]+")
    private val GROUPED = Regex("""(?<=\d)[,٬](?=\d)""")
    private val BALANCE = Regex("""(?:$BALANCE_WORDS)\s*[:：]?\s*-?\s*(\d+)-?""")
    private val MINUS_BEFORE = Regex("""(?<![\d.\-])-\s?(\d+)(?![\d.])""")
    private val MINUS_AFTER = Regex("""(?<![\d.])(\d+)\s?-(?![\d\-])""")
    private val IN_WORDS = listOf("واریز", "افزایش", "بستانکار", "انتقال به حساب شما", "دریافتی")
    private val PLUS_NUMBER = Regex("""\+\s?\d|\d\s?\+""")
    private val WITHDRAW_GLUED = Regex("""(?<![\p{L}\-])(?<!قابل )برداشت(\d+)(?![\d.\-])""")

    /** True for any money-in SMS: a plus-signed number or a money-in word. Such an SMS is never a spend. */
    fun isMoneyIn(body: String): Boolean {
        val t = normalize(body)
        return PLUS_NUMBER.containsMatchIn(t) || IN_WORDS.any { t.contains(it) }
    }

    /** ي/ى→ی, ك→ک, Persian/Arabic digits→ASCII, other minus signs→'-', thousands separators removed. */
    fun normalize(text: String): String {
        val sb = StringBuilder(text.length)
        for (ch in text) {
            when (ch) {
                'ي', 'ى' -> sb.append('ی')
                'ك' -> sb.append('ک')
                in '۰'..'۹' -> sb.append('0' + (ch - '۰'))
                in '٠'..'٩' -> sb.append('0' + (ch - '٠'))
                '\u2212', '\u2012', '\u2013', '\u2014', '\uFE63', '\uFF0D' -> sb.append('-')
                '\u200C', '\u200D', '\u200E', '\u200F', '\u202A', '\u202B', '\u202C', '\u202D', '\u202E',
                '\u2066', '\u2067', '\u2068', '\u2069', '\uFEFF' -> {}
                else -> sb.append(ch)
            }
        }
        return SPACES.replace(GROUPED.replace(sb.toString(), ""), " ")
    }

    fun toToman(rial: Long): Long = rial / 10

    /** True when the SMS labels its amounts «تومان» (or "toman"); every other SMS amount is rial. */
    fun labeledToman(body: String): Boolean {
        val t = normalize(body).lowercase()
        return t.contains("تومان") || t.contains("toman")
    }

    /** SMS number to toman: as is when labeled «تومان», otherwise rial / 10. */
    fun amountToman(body: String, value: Long): Long = if (labeledToman(body)) value else toToman(value)

    private val OTP = Regex(
        """رمز|otp|verification|کد[\s\u200c]*ت(?:أی|اٴی|ائ|ای)ید|کد[\s\u200c]*فعال[\s\u200c]*سازی""",
        RegexOption.IGNORE_CASE,
    )

    /** Password, OTP, confirmation and activation messages are never spends; a bare «کد» is not enough. */
    fun isOtp(body: String): Boolean = OTP.containsMatchIn(normalize(body))

    fun hasBalanceLine(body: String): Boolean = normalize(body).contains("مانده")

    /** Balance in toman from the number after «مانده»/«موجودی», or null. */
    fun balanceToman(body: String): Long? =
        BALANCE.find(normalize(body))?.groupValues?.get(1)?.toLongOrNull()?.let { toToman(it) }

    /** Rial values of every signed number outside the balance segment. */
    fun minusCandidates(body: String): List<Long> {
        val text = BALANCE.replace(normalize(body)) { " ".repeat(it.value.length) }
        val found = sortedMapOf<Int, Long>()
        for (re in listOf(MINUS_BEFORE, MINUS_AFTER)) {
            re.findAll(text).forEach { m ->
                val g = m.groups[1]!!
                g.value.toLongOrNull()?.let { found[g.range.first] = it }
            }
        }
        return found.values.toList()
    }

    /** The withdrawal when exactly one signed number is found; null for none or several. */
    fun autoDetect(body: String): Result? {
        if (isMoneyIn(body)) return null
        val c = minusCandidates(body)
        if (c.size != 1) return null
        val toman = amountToman(body, c[0])
        if (toman <= 0) return null
        return Result(-toman, balanceToman(body))
    }

    /**
     * Rial value when the SMS writes «برداشت» immediately followed by its amount, with no space and no
     * sign (e.g. «برداشت260,000,700» above a «مانده4,088,152» line). Null for none or several, for any
     * money-in SMS and when the SMS also has a minus-signed amount (that one is the minus rule's).
     * The balance segment is blanked first, so «مانده» is never the amount.
     */
    fun withdrawGlued(body: String): Long? {
        if (isMoneyIn(body)) return null
        if (minusCandidates(body).isNotEmpty()) return null
        val text = BALANCE.replace(normalize(body)) { " ".repeat(it.value.length) }
        val found = WITHDRAW_GLUED.findAll(text).toList()
        if (found.size != 1) return null
        return found[0].groupValues[1].toLongOrNull()?.takeIf { it > 0 }
    }

    /** [withdrawGlued] in toman as a spend, or null. */
    fun withdrawGluedResult(body: String): Result? {
        val rial = withdrawGlued(body) ?: return null
        val toman = amountToman(body, rial)
        if (toman <= 0) return null
        return Result(-toman, balanceToman(body))
    }

    /** One decision per SMS body: money-in is never a spend; otherwise auto-detect. */
    fun parse(body: String): Result? =
        if (isMoneyIn(body)) null else autoDetect(body)
}
