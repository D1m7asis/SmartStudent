package ru.smartstudent.app

import android.content.Context
import android.content.Intent
import android.graphics.PixelFormat
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.compose.ui.graphics.toArgb
import org.json.JSONObject

private class OverlayHandle(context: Context) : TextView(context) {
    override fun performClick(): Boolean = super.performClick()
}

private class ReadingScrollView(context: Context, val onRead: () -> Unit) : ScrollView(context) {
    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val cap = minOf((300 * resources.displayMetrics.density).toInt(), resources.displayMetrics.heightPixels / 2)
        super.onMeasure(widthMeasureSpec, MeasureSpec.makeMeasureSpec(
            minOf(cap, MeasureSpec.getSize(heightMeasureSpec)), MeasureSpec.AT_MOST))
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        if (event.actionMasked == MotionEvent.ACTION_DOWN) onRead()
        if (event.actionMasked == MotionEvent.ACTION_UP) performClick()
        return super.onTouchEvent(event)
    }
    override fun performClick(): Boolean = super.performClick()
}

/** Small native window owned by the microphone service, released with that service. */
class AnswerOverlay(private val context: Context, private val onAnswerNow: () -> Unit = {}) {
    private val manager = context.getSystemService(WindowManager::class.java)
    private val main = Handler(Looper.getMainLooper())
    private var root: LinearLayout? = null
    private var expanded = false
    private var signature = ""
    private var readIds = emptySet<String>()
    private var state = LectureView()
    private var scroll: ScrollView? = null
    private var follow = true
    private val params = WindowManager.LayoutParams(WindowManager.LayoutParams.WRAP_CONTENT,
        WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
        WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,
        PixelFormat.TRANSLUCENT).apply { gravity = Gravity.TOP or Gravity.START; x = 16; y = 180 }

    private fun dp(value: Int) = (value * context.resources.displayMetrics.density).toInt()
    private val colors = StudentColors
    private fun text(value: String, size: Float = 14f, color: Int = colors.onSurface.toArgb()) = TextView(context).apply {
        textSize = size
        setTextColor(color)
        setLineSpacing(dp(2).toFloat(), 1f)
        setPadding(dp(8), dp(2), dp(8), dp(4))
        showAnswer(value)
    }
    private fun action(label: String, primary: Boolean = false, action: () -> Unit) = Button(context).apply {
        text = label
        isAllCaps = false
        textSize = if (primary) 14f else 12f
        letterSpacing = 0f
        minimumWidth = 0
        minimumHeight = dp(44)
        stateListAnimator = null
        setPadding(dp(2), dp(4), dp(2), dp(4))
        setTextColor((if (primary) colors.onPrimary else colors.onSecondaryContainer).toArgb())
        background = GradientDrawable().apply {
            if (primary) {
                orientation = GradientDrawable.Orientation.LEFT_RIGHT
                setColors(intArrayOf(0xFFCAB8FF.toInt(), 0xFFAAA6FF.toInt(), 0xFF96C4FF.toInt()))
            } else setColor(StudentColors.secondaryContainer.toArgb())
            cornerRadius = dp(12).toFloat()
        }
        setOnClickListener { action() }
    }

    fun render(next: LectureView) {
        if (Looper.myLooper() != Looper.getMainLooper()) { main.post { render(next) }; return }
        state = next
        if (!next.running || !next.overlay || !Settings.canDrawOverlays(context)) { close(); return }
        val answers = questionCards(next.events, true)
        val ids = answers.groupBy { it.optString("id") }.map { (id, group) ->
            "$id:${if (group.any { it.optString("type") == "answer" }) "answer" else "question"}"
        }.toSet()
        val unread = (ids - readIds).size
        val nextSignature = "${next.session}:$expanded:$unread:${next.hasSpeech}:${next.requesting}:${next.requestError}:" + answers.joinToString { "${it.optString("id")}:${it.optLong("seq")}" }
        if (signature == nextSignature && root != null) return
        signature = nextSignature
        val previousScroll = scroll?.scrollY ?: 0
        root?.let { runCatching { manager.removeView(it) } }
        val panel = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL; setPadding(dp(8), dp(8), dp(8), dp(8))
            background = GradientDrawable().apply {
                setColor(StudentColors.surfaceContainerLow.toArgb())
                cornerRadius = dp(20).toFloat()
                setStroke(dp(1), StudentColors.primaryContainer.toArgb())
            }
            elevation = dp(12).toFloat()
        }
        val header = OverlayHandle(context).apply {
            text = if (expanded) "⠿   Ответы · ${answers.size}" else "✦  Ответы${if (unread > 0) " · +$unread" else ""}"
            textSize = 14f
            gravity = if (expanded) Gravity.CENTER_VERTICAL else Gravity.CENTER
            minimumHeight = dp(36)
            setTextColor(colors.onPrimaryContainer.toArgb())
            setPadding(dp(8), dp(2), dp(8), dp(4))
            setTypeface(null, Typeface.BOLD); contentDescription = if (expanded) "Переместить окно ответов" else "Развернуть окно ответов"
            setOnClickListener { expanded = !expanded; if (expanded) readIds = ids; signature = ""; render(state) }
        }
        var touchX = 0f; var touchY = 0f; var initialX = 0; var initialY = 0; var moved = false
        header.setOnTouchListener { view, event ->
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> { touchX = event.rawX; touchY = event.rawY; initialX = params.x; initialY = params.y; moved = false; true }
                MotionEvent.ACTION_MOVE -> {
                    val dx = event.rawX - touchX; val dy = event.rawY - touchY
                    if (kotlin.math.abs(dx) + kotlin.math.abs(dy) > dp(8)) moved = true
                    if (moved) {
                        params.x = (initialX + dx.toInt()).coerceIn(0, (context.resources.displayMetrics.widthPixels - panel.width).coerceAtLeast(0))
                        params.y = (initialY + dy.toInt()).coerceIn(0, (context.resources.displayMetrics.heightPixels - panel.height).coerceAtLeast(0))
                        runCatching { manager.updateViewLayout(panel, params) }
                    }; true
                }
                MotionEvent.ACTION_UP -> { if (!moved) view.performClick(); true }
                else -> false
            }
        }
        panel.addView(header)
        if (expanded) {
            readIds = ids
            val content = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
            val grouped = answers.takeLast(8)
            if (grouped.isEmpty()) content.addView(text("Новые ответы появятся здесь.", 13f, colors.onSurfaceVariant.toArgb()))
            grouped.forEachIndexed { index, event ->
                val payload = event.optJSONObject("payload") ?: JSONObject()
                if (index > 0) content.addView(View(context).apply { setBackgroundColor(colors.outlineVariant.toArgb()) },
                    LinearLayout.LayoutParams(-1, dp(1)).apply { setMargins(dp(8), dp(6), dp(8), dp(6)) })
                val question = payload.optString("question")
                if (question.isNotBlank()) content.addView(text(question, 13f, colors.primary.toArgb()).apply {
                    setTypeface(null, Typeface.BOLD)
                })
                val short = payload.optString("short", payload.optString("message", "Ищу ответ…"))
                content.addView(text(short))
                val example = payload.optString("example").trim()
                if (example.isNotEmpty() && example != short.trim()) content.addView(text(example, 13f, colors.onSurfaceVariant.toArgb()))
                val limitation = payload.optString("limitation")
                if (limitation.isNotBlank()) content.addView(text(limitation, 12f, colors.error.toArgb()))
            }
            scroll = ReadingScrollView(context) { follow = false }.apply { addView(content) }
            panel.addView(scroll, LinearLayout.LayoutParams(-1, -2))
            if (next.requestError.isNotEmpty()) panel.addView(text(next.requestError, 13f, colors.error.toArgb()))
            panel.addView(action(if (next.requesting) "Отправляю…" else "Ответить сейчас", true, onAnswerNow).apply {
                isEnabled = next.hasSpeech && !next.requesting
                alpha = if (isEnabled) 1f else 0.5f
                setTypeface(null, Typeface.BOLD)
            }, LinearLayout.LayoutParams(-1, dp(48)).apply { setMargins(dp(3), dp(8), dp(3), dp(4)) })
            val controls = LinearLayout(context)
            controls.addView(action("↓") { follow = true; scroll?.fullScroll(View.FOCUS_DOWN) }.apply {
                contentDescription = "К новым ответам"
                textSize = 18f
            }, LinearLayout.LayoutParams(dp(44), -2))
            controls.addView(action("Открыть") {
                context.startActivity(Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP))
            }, LinearLayout.LayoutParams(0, -2, 1f))
            controls.addView(action("Свернуть") { expanded = false; signature = ""; render(state) }, LinearLayout.LayoutParams(0, -2, 1f))
            controls.addView(action("Скрыть") {
                context.getSharedPreferences("connection", Context.MODE_PRIVATE).edit().putBoolean("overlay", false).apply()
                LectureState.view.value = LectureState.view.value.copy(overlay = false)
                close()
            }, LinearLayout.LayoutParams(0, -2, 1f))
            panel.addView(controls)
            for (i in 0 until controls.childCount) {
                (controls.getChildAt(i).layoutParams as LinearLayout.LayoutParams).setMargins(dp(3), dp(4), dp(3), 0)
            }
        }
        params.width = dp(if (expanded) 332 else 152).coerceAtMost(context.resources.displayMetrics.widthPixels - dp(24))
        params.x = params.x.coerceAtMost((context.resources.displayMetrics.widthPixels - params.width).coerceAtLeast(0))
        root = panel
        runCatching { manager.addView(panel, params) }.onFailure { root = null }
        scroll?.post { if (follow) scroll?.fullScroll(View.FOCUS_DOWN) else scroll?.scrollTo(0, previousScroll) }
    }

    fun close() {
        if (Looper.myLooper() != Looper.getMainLooper()) { main.post { close() }; return }
        root?.let { runCatching { manager.removeView(it) } }
        root = null; scroll = null; signature = ""
    }
}
