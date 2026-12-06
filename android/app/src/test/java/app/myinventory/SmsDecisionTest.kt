package app.myinventory

import org.junit.Assert.*
import org.junit.Test

class SmsDecisionTest {
    private val d = SmsDecision
    private val kw = listOf(SmsKeywords.DEFAULT)

    private val sampleA = "10.8612099.1\n-50,000,000\n08/05_15:38\nمانده: 1,792,003,671"
    private val sampleB = "بانك ملي ايران\nانتقالي:3,620,000-\nحساب:87009\nمانده:18,427,977\n0803-22:34"

    @Test fun sampleAEndToEnd() {
        val s = d.decide(sampleA, kw)!!
        assertEquals("5000000", s.amountToman)
        assertEquals(SmsDecision.Path.AUTO, s.path)
        assertFalse(s.note.contains("1792003671") || s.note.contains("1,792,003,671"))
        assertFalse(s.note.contains("8612099"))
    }

    @Test fun sampleBEndToEnd() {
        val s = d.decide(sampleB, kw)!!
        assertEquals("362000", s.amountToman)
        assertEquals(SmsDecision.Path.AUTO, s.path)
        assertFalse(s.note.contains("18,427,977"))
        assertFalse(s.note.contains("87009"))
    }

    @Test fun autoNeedsABalanceLine() {
        assertNull(d.decide("سلام -50,000 ممنون", kw))
    }

    @Test fun otpIsSkipped() {
        assertNull(d.decide("رمز پویا: 123456\n-50,000\nمانده: 1,000", kw))
        assertNull(d.decide("OTP 123456 -50,000 مانده 1,000", kw))
        assertNull(d.decide("کد تایید 1234\nبرداشت 50,000 ریال", kw))
    }

    @Test fun keywordGateNeedsAMinusAmount() {
        val s = d.decide("برداشت 120,000-\nحساب ****", kw)!!
        assertEquals("12000", s.amountToman)
        assertEquals(SmsDecision.Path.KEYWORD, s.path)
        assertEquals("120000", d.decide("برداشت -120,000 تومان", kw)!!.amountToman)
        assertNull(d.decide("برداشت 120,000\nحساب ****", kw))  // no minus: never a spend
        assertNull(d.decide("برداشت 120,000 ریال", kw))
        assertNull(d.decide("خرید -120,000", kw))  // minus but no keyword and no «مانده»: filtered out
    }

    @Test fun moneyInIsNeverASpendOnAnyPath() {
        val fakes = listOf(
            "بانک تست\nمبلغ +2,000,000\nمانده 7",
            "بانک تست\nمبلغ 2,000,000+\nمانده 7",
            "بانک تست\nواریز 2,000,000-\nمانده 7",
            "برداشت واریز -2,000,000",
            "افزایش موجودی -2,000,000\nمانده 7",
            "بستانکار 2,000,000-\nمانده 7",
            "+2,000,000\nمانده: 9,000,000",
            "انتقال به حساب شما -2,000,000 برداشت",
        )
        for (sms in fakes) {
            assertNull(sms, d.decide(sms, kw + "بانک"))
            assertNull(sms, SmsParser.parse(sms))
        }
    }

    @Test fun tomanLabelKeepsAutoAmount() {
        assertEquals("50000", d.decide("-50,000 تومان\nمانده: 1,000", kw)!!.amountToman)
    }

    @Test fun noGateNoSpend() {
        assertNull(d.decide("خرید 50,000 ریال", kw))
        assertNull(d.decide("واریز 50,000\nمانده: 1,000", kw))
        assertNull(d.decide("", kw))
    }

    @Test fun cancelledTemplatePathDoesNotCreateSpends() {
        // Unsigned / multi-minus SMS that only the removed template path could have matched.
        assertNull(d.decide("بانک تست\nمبلغ 2,000,000\nتاریخ 1405/08/06-21:15\nمانده 7", emptyList()))
        assertNull(d.decide("بانک تست\nمبلغ 2,000,000-\nکارمزد 7,000-\nمانده 5", emptyList()))
    }

    @Test fun smsLogPruneAndJson() {
        val now = 1_000_000_000_000L
        val day = 24L * 60 * 60 * 1000
        val old = SmsLog.Entry(now - 91 * day, "S", "old")
        val future = SmsLog.Entry(now + day, "S", "future")
        val many = (1..250).map { SmsLog.Entry(now - it * 1000L, "S", "b$it") }
        val kept = SmsLog.prune(many + old + future, now)
        assertEquals(SmsLog.MAX_ENTRIES, kept.size)
        assertEquals("b1", kept.last().body)
        assertFalse(kept.any { it.body == "old" || it.body == "future" })
        assertEquals(kept, SmsLog.fromJson(SmsLog.toJson(kept)))
        assertEquals(emptyList<SmsLog.Entry>(), SmsLog.fromJson("{"))
    }

    @Test
    fun purchaseWithTrackingCodeIsSaved() {
        val body = "خرید\n-1,250,000\nکد پیگیری 778812\nمانده 9,000,000"
        val s = d.decide(body, kw)!!
        assertEquals("125000", s.amountToman)
        assertEquals(SmsDecision.Path.AUTO, s.path)
    }

    @Test
    fun eachSkipPhraseIsSkipped() {
        val phrases = listOf(
            "رمز", "رمز پویا", "OTP", "otp", "کد تایید", "کد تأیید", "کد تائید", "كد تاييد", "کدتایید",
            "کد فعالسازی", "کد فعال‌سازی", "کد فعال سازی", "کد‌فعالسازی", "Verification", "VERIFICATION code",
        )
        for (p in phrases) {
            val body = "$p 4821\n-1,250,000\nمانده 9,000,000"
            assertTrue(p, SmsParser.isOtp(body))
            assertNull(p, d.decide(body, kw))
        }
    }

    @Test
    fun bareCodeDoesNotSkip() {
        assertFalse(SmsParser.isOtp("کد پیگیری 778812"))
        assertFalse(SmsParser.isOtp("کد شعبه 12"))
    }

    private val glued = "حساو1234567890\nبرداشت260,000,700\nمانده9,876,543\n05/08/18-19:45"

    @Test fun gluedWithdrawSampleEndToEnd() {
        val s = d.decide(glued, kw)!!
        assertEquals("26000070", s.amountToman)
        assertEquals(SmsDecision.Path.WITHDRAW, s.path)
        assertFalse(s.note.contains("1234567890"))
        assertFalse(s.note.contains("9,876,543") || s.note.contains("9876543") || s.note.contains("987654"))
        assertFalse(s.note.contains("مانده"))
        assertTrue(s.note.startsWith("حساو**** برداشت"))
    }

    @Test fun gluedWithdrawVariantsEndToEnd() {
        val fa = "حساو۱۲۳۴۵۶۷۸۹۰\nبرداشت۲۶۰٬۰۰۰٬۷۰۰\nمانده۹٬۸۷۶٬۵۴۳\n۰۵/۰۸/۱۸-۱۹:۴۵"
        val s = d.decide(fa, kw)!!
        assertEquals("26000070", s.amountToman)
        assertFalse(s.note.contains("۱۲۳۴۵۶۷۸۹۰") || s.note.contains("۹٬۸۷۶٬۵۴۳"))
        val marked = "\u200Fحساو1234567890\n\u202Bبرداشت\u200E260,000,700\u202C\nمانده\u200E9,876,543\n05/08/18-19:45"
        assertEquals("26000070", d.decide(marked, kw)!!.amountToman)
        assertFalse(d.decide(marked, kw)!!.note.contains("1234567890"))
    }

    @Test fun gluedDepositIsNeverASpend() {
        assertNull(d.decide("حساو1234567890\nواریز260,000,700\nمانده9,876,543\n05/08/18-19:45", kw))
        assertNull(d.decide("حساو1234567890\nواریز260,000,700\nمانده9,876,543", listOf("برداشت", "واریز")))
    }

    @Test fun gluedWithdrawStillNeedsAKeyword() {
        assertNull(d.decide(glued, listOf("خرید")))
        assertEquals(SmsDecision.Path.WITHDRAW, d.decide(glued, listOf("خرید", "برداشت"))!!.path)
    }

    @Test fun minusRuleStillWinsOverGlued() {
        val s = d.decide("برداشت120,000-\nمانده9,876,543", kw)!!
        assertEquals(SmsDecision.Path.AUTO, s.path)
        assertEquals("12000", s.amountToman)
    }
}
