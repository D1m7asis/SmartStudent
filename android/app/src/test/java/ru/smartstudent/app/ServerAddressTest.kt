package ru.smartstudent.app

import org.junit.Assert.*
import org.junit.Test

class ServerAddressTest {
    @Test fun onlyNumericPrivateAddressesAllowLocalHttp() {
        listOf("http://192.168.1.2:8000", "http://10.2.0.5:8000", "http://172.16.5.1:8000", "http://100.100.1.2:8000", "http://127.0.0.1:8000")
            .forEach { assertTrue(it, privateServerAddress(it)) }
        listOf("http://8.8.8.8:8000", "http://192.168.evil.com", "http://10.999.0.1", "http://user:pass@192.168.1.2", "http://172.32.1.2", "http://example.com")
            .forEach { assertFalse(it, privateServerAddress(it)) }
    }
}
