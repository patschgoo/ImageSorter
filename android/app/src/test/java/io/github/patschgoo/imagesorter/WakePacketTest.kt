package io.github.patschgoo.imagesorter

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class WakePacketTest {
    @Test
    fun packetIsSixFfThenTheMacSixteenTimes() {
        val p = WakePacket.of("AA:BB:CC:DD:EE:0F")
        assertEquals(102, p.size)
        assertTrue((0 until 6).all { p[it] == 0xFF.toByte() })
        for (i in 0 until 16) {
            assertEquals(0xAA.toByte(), p[6 + i * 6])
            assertEquals(0x0F.toByte(), p[6 + i * 6 + 5])
        }
        assertEquals(WakePacket.of("aa-bb-cc-dd-ee-0f").toList(), p.toList())
    }

    @Test(expected = IllegalArgumentException::class)
    fun aShortMacIsRefused() {
        WakePacket.of("AA:BB:CC")
    }

    @Test
    fun targetsAlwaysIncludeEveryoneOnTheNetwork() {
        assertEquals(listOf("192.168.1.255", "255.255.255.255"), WakePacket.targets(listOf("192.168.1.255", "")))
    }
}
