package ru.smartstudent.app

import android.Manifest
import android.content.Intent
import androidx.core.content.ContextCompat
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.rule.GrantPermissionRule
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

/** Opt-in live test. Private pilot.json is pushed with run-as, never embedded in APK. */
@RunWith(AndroidJUnit4::class)
class PilotTest {
    @get:Rule val microphone: GrantPermissionRule = GrantPermissionRule.grant(Manifest.permission.RECORD_AUDIO)

    @Test fun liveConnectionAndBackgroundMicrophone() = runBlocking {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val context = instrumentation.targetContext
        val config = File(context.filesDir, "pilot.json")
        assumeTrue("Live pilot configuration not supplied", config.isFile)
        val data = JSONObject(config.readText())
        config.delete()
        val settings = ConnectionSettings(context)
        settings.baseUrl = data.getString("url")
        settings.token = data.getString("token")
        val api = Api(settings.baseUrl, settings.token)
        assertEquals("ok", JSONObject(api.call("/health")).getString("status"))
        val course = JSONObject(api.call("/courses", "POST", JSONObject().put("name", "Android pilot")))
        api.upload(course.getString("id"), "test-notes.txt", "Первичный ключ однозначно идентифицирует строку таблицы. Внешний ключ ссылается на ключ другой таблицы и обеспечивает ссылочную целостность.".toByteArray())
        var indexed = false
        for (attempt in 0 until 120) {
            val documents = org.json.JSONArray(api.call("/courses/${course.getString("id")}/documents"))
            if (documents.getJSONObject(0).getString("status") == "ready") { indexed = true; break }
            assertNotEquals("Document indexing failed", "error", documents.getJSONObject(0).getString("status"))
            Thread.sleep(1000)
        }
        assertTrue("Wait for actual ready state before testing retrieval", indexed)
        val session = JSONObject(api.call("/sessions", "POST", JSONObject().put("course_id", course.getString("id"))))
        val sid = session.getString("id")
        val scenario = ActivityScenario.launch(MainActivity::class.java)
        try {
            scenario.onActivity { activity ->
                ContextCompat.startForegroundService(activity, Intent(activity, LectureService::class.java).putExtra("session", sid))
            }
            Thread.sleep(8000)
            api.call("/sessions/$sid/question", "POST", JSONObject().put("text", "Чем первичный ключ отличается от внешнего?"))
            for (attempt in 0 until 30) {
                if (LectureState.view.value.events.any { it.optString("type") == "answer" }) break
                Thread.sleep(1000)
            }
            val answer = LectureState.view.value.events.lastOrNull { it.optString("type") == "answer" }
            assertNotNull("Actual local-model answer reaches Android over WebSocket", answer)
            assertFalse("Compact stream omits source data", answer!!.getJSONObject("payload").has("sources"))
            val saved = api.history(sid).events.last { it.optString("type") == "answer" && it.optString("id") == answer.getString("id") }
            assertTrue("Answer cites uploaded material on PC", saved.getJSONObject("payload").getJSONArray("sources").length() > 0)
            instrumentation.uiAutomation.takeScreenshot()?.let { bitmap ->
                File(context.filesDir, "pilot-screen.png").outputStream().use { bitmap.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, it) }
            }
            instrumentation.uiAutomation.executeShellCommand("input keyevent KEYCODE_HOME").close()
            instrumentation.uiAutomation.executeShellCommand("input keyevent KEYCODE_SLEEP").close()
            Thread.sleep(12000)
            assertTrue("Foreground microphone service remains alive", LectureState.view.value.running)
            val remote = JSONObject(api.call("/sessions/$sid"))
            assertTrue("Audio packets acknowledged by actual backend", remote.getLong("last_seq") >= 10)
            val stopStarted = android.os.SystemClock.elapsedRealtime()
            context.startService(Intent(context, LectureService::class.java).setAction("STOP"))
            while (LectureState.view.value.running && android.os.SystemClock.elapsedRealtime() - stopStarted < 1000) Thread.sleep(20)
            assertFalse("Stop immediately updates recording state", LectureState.view.value.running)
        } finally {
            instrumentation.uiAutomation.executeShellCommand("input keyevent KEYCODE_WAKEUP").close()
            context.startService(Intent(context, LectureService::class.java).setAction("STOP"))
            api.call("/sessions/$sid/stop", "POST")
            scenario.close()
        }
    }
}
