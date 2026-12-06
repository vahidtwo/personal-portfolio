package app.myinventory

import org.junit.Assert.*
import org.junit.Test

class SmsParserTest {
    private val p = SmsParser

    private val sampleA = "10.8612099.1\n-50,000,000\n08/05_15:38\nمانده: 1,792,003,671"
    private val sampleB = "بانك ملي ايران\nانتقالي:3,620,000-\nحساب:87009\nمانده:18,427,977\n0803-22:34"

    @Test fun sampleAMinusBefore() {
        val r = p.parse(sampleA)!!
        assertEquals(-5_000_000L, r.amountToman)
        assertEquals(179_200_367L, r.balanceToman)
    }

    @Test fun sampleBMinusAfterArabicLetters() {
        val r = p.parse(sampleB)!!
        assertEquals(-362_000L, r.amountToman)
        assertEquals(1_842_797L, r.balanceToman)
    }

    @Test fun samplesOnOneLineWithSlashes() {
        assertEquals(-5_000_000L, p.parse("10.8612099.1 / -50,000,000 / 08/05_15:38 / مانده: 1,792,003,671")!!.amountToman)
        assertEquals(-362_000L, p.parse("بانك ملي ايران / انتقالي:3,620,000- / حساب:87009 / مانده:18,427,977 / 0803-22:34")!!.amountToman)
    }

    @Test fun normalizeLettersDigitsSeparators() {
        assertEquals("بانک ملی ایران", p.normalize("بانك ملي ايران"))
        assertEquals("1234567", p.normalize("۱٬۲۳۴٬۵۶۷"))
        assertEquals("1234567", p.normalize("١,٢٣٤,٥٦٧"))
        assertEquals("-50", p.normalize("\u221250"))
        assertEquals("a, b", p.normalize("a, b"))
    }

    @Test fun persianDigitsAndMinusVariants() {
        assertEquals(-5_000_000L, p.parse("برداشت\n-۵۰٬۰۰۰٬۰۰۰\nمانده: ۱۰۰")!!.amountToman)
        assertEquals(-5_000_000L, p.parse("برداشت\n٥٠,٠٠٠,٠٠٠-\nمانده: ١٠٠")!!.amountToman)
        assertEquals(-5_000_000L, p.parse("\u221250,000,000")!!.amountToman)
        assertEquals(-5_000_000L, p.parse("\u200F-50,000,000\u200F")!!.amountToman)
    }

    @Test fun balanceIsNeverTheAmount() {
        assertNull(p.parse("حساب 12345\nمانده: -1,000,000"))
        assertNull(p.parse("مانده:1,000,000-"))
        assertEquals(-100L, p.parse("-1,000\nمانده:-2,000")!!.amountToman)
        assertEquals(-100L, p.parse("-1,000\nموجودی: 2,000-")!!.amountToman)
    }

    @Test fun datesTimesAndAccountsAreNotAmounts() {
        assertTrue(p.minusCandidates("0803-22:34\n1405-08-05\n10.8612099.1\n08/05_15:38").isEmpty())
        assertEquals(listOf(10_000L), p.minusCandidates("1405-08-05 -10,000"))
    }

    @Test fun depositsAndUnsignedAreIgnored() {
        assertNull(p.parse("واریز:3,620,000+\nمانده:18,427,977"))
        assertNull(p.parse("واریز 3,620,000\nمانده:18,427,977"))
        assertNull(p.parse("خرید 3,620,000 ریال"))
        assertNull(p.parse(""))
    }

    @Test fun severalCandidatesAreNotConfident() {
        assertNull(p.autoDetect("-1,000\n-2,000"))
        assertNull(p.parse("-1,000\n2,000-"))
    }

    @Test fun tooSmallForATomanIsIgnored() {
        assertNull(p.parse("-9"))
        assertEquals(-1L, p.parse("-19")!!.amountToman)
    }

    @Test fun unsignedWithdrawWordAloneIsNotASpend() {
        // Cancelled template path used to catch unsigned amounts; auto-detect still needs a minus.
        assertNull(p.parse("بانک تست\nبرداشت مبلغ ۳۰۰٬۰۰۰ ریال\nحساب 1111\nمانده 8,000,000"))
        assertNull(p.parse("بانک\nمبلغ 2,000,000\nمانده 5"))
    }

    @Test fun plusAndMoneyInWordsAreMoneyIn() {
        assertTrue(p.isMoneyIn("+1,000"))
        assertTrue(p.isMoneyIn("1,000+"))
        assertTrue(p.isMoneyIn("1,000 +"))
        assertTrue(p.isMoneyIn("واريز 1,000"))  // Arabic yeh
        assertTrue(p.isMoneyIn("افزایش 1,000"))
        assertFalse(p.isMoneyIn("-1,000\nمانده 5"))
        assertNull(p.autoDetect("+50,000\n-1,000\nمانده 5"))
    }

    private val glued = "حساو1234567890\nبرداشت260,000,700\nمانده9,876,543\n05/08/18-19:45"

    @Test fun gluedWithdrawIsTheAmountNotTheBalance() {
        assertEquals(260000700L, p.withdrawGlued(glued))
        val r = p.withdrawGluedResult(glued)!!
        assertEquals(-26000070L, r.amountToman)
        assertEquals(987654L, r.balanceToman)
        assertNull(p.autoDetect(glued))  // the minus rule is unchanged: no signed number here
    }

    @Test fun gluedWithdrawPersianDigitsSeparatorsAndMarks() {
        val fa = "حساو۱۲۳۴۵۶۷۸۹۰\nبرداشت۲۶۰٬۰۰۰٬۷۰۰\nمانده۹٬۸۷۶٬۵۴۳\n۰۵/۰۸/۱۸-۱۹:۴۵"
        assertEquals(260000700L, p.withdrawGlued(fa))
        val marked = "\u200Fحساو1234567890\n\u202Bبرداشت\u200E260,000,700\u202C\nمانده\u200E9,876,543\n\u200E05/08/18-19:45"
        assertEquals(260000700L, p.withdrawGlued(marked))
        assertEquals(260000700L, p.withdrawGlued("حساو1234567890\nبر\u200Cداشت260,000,700\nمانده9,876,543"))
        assertEquals(260000700L, p.withdrawGlued("حساو1234567890\nبرداشت260٬000٬700\nمانده9٬876٬543"))
    }

    @Test fun gluedWithdrawTomanLabel() {
        assertEquals(-260000700L, p.withdrawGluedResult("برداشت260,000,700 تومان\nمانده9,876,543")!!.amountToman)
    }

    @Test fun gluedWithdrawNarrowCases() {
        assertNull(p.withdrawGlued("حساو1234567890\nواریز260,000,700\nمانده9,876,543\n05/08/18-19:45"))
        assertNull(p.withdrawGlued("حساو1234567890\nمانده9,876,543\n05/08/18-19:45"))  // balance only
        assertNull(p.withdrawGlued("برداشت 260,000,700\nمانده9,876,543"))  // space: not this format
        assertNull(p.withdrawGlued("برداشت-260,000,700\nمانده9,876,543"))  // minus: the minus rule's
        assertNull(p.withdrawGlued("برداشت260,000,700-\nمانده9,876,543"))
        assertNull(p.withdrawGlued("برداشت260,000,700\nبرداشت1,000\nمانده9,876,543"))  // two: not confident
        assertNull(p.withdrawGlued("قابل برداشت260,000,700"))
        assertNull(p.withdrawGlued("برداشت+260,000,700\nمانده9,876,543"))
        assertNull(p.withdrawGlued("حساو1234567890\nمانده9,876,543\nبرداشت"))  // «مانده» is never the amount
    }
}
