package ru.smartstudent.app

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Typeface
import android.util.TypedValue
import android.widget.TextView
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.rememberTransformableState
import androidx.compose.foundation.gestures.transformable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import io.noties.markwon.AbstractMarkwonPlugin
import io.noties.markwon.Markwon
import io.noties.markwon.MarkwonVisitor
import io.noties.markwon.core.MarkwonTheme
import io.noties.markwon.ext.latex.JLatexMathPlugin
import io.noties.markwon.ext.tables.TablePlugin
import io.noties.markwon.inlineparser.MarkwonInlineParserPlugin
import kotlinx.coroutines.CancellationException
import org.commonmark.node.Link
import org.commonmark.node.Text as MarkdownText
import java.util.concurrent.Executors

// Markwon expects doubled delimiters for inline math and separate lines for blocks.
// Leave code samples and escaped dollar signs intact.
private val math = Regex("""(?s)```.*?```|~~~.*?~~~|`[^`\n]*`|\\\$|\\\[(.+?)\\\]|\\\((.+?)\\\)|\$\$(.+?)\$\$|\$(?!\s)([^\n$]+?)(?<!\s)\$""")
private val unsafeMacro = Regex("""\\(?:newcommand|renewcommand|newenvironment|renewenvironment|def|includegraphics|input|include|resizebox|scalebox|rule|href|url)\b""")
private val url = Regex("""https?://[^\s<>]+""", RegexOption.IGNORE_CASE)

internal fun normalizeMath(source: String): String {
    if (unsafeMacro.containsMatchIn(source)) return source.replace("$", "\\$")
    return math.replace(source) { match ->
        val expression = match.groups.drop(1).firstOrNull { it != null }?.value?.trim() ?: return@replace match.value
        if (expression.isEmpty() || expression.length > 1200) return@replace "`$expression`"
        if (match.groups[1] != null || match.groups[3] != null) "\n$$\n$expression\n$$\n"
        else "$$" + expression + "$$"
    }.trim()
}

private object AnswerRenderer {
    private var cached: Markwon? = null
    private var fontSize = 0f
    private val mathWorker = Executors.newSingleThreadExecutor()

    fun get(context: Context): Markwon {
        val metrics = context.resources.displayMetrics
        val size = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_SP, 15f, metrics)
        cached?.let { if (fontSize == size) return it }
        val colors = StudentColors
        val renderer = Markwon.builder(context.applicationContext)
            .usePlugin(MarkwonInlineParserPlugin.create())
            .usePlugin(JLatexMathPlugin.create(size, size * 1.17f) { config ->
                config.inlinesEnabled(true).executorService(mathWorker)
                config.theme().textColor(colors.onSurface.toArgb())
                // The span retains the source when a formula is not supported.
                config.errorHandler { _, _ -> null }
            })
            .usePlugin(TablePlugin.create { theme ->
                theme.tableCellPadding((metrics.density * 5).toInt())
                    .tableBorderColor(colors.outlineVariant.toArgb()).tableBorderWidth(1)
                    .tableHeaderRowBackgroundColor(colors.secondaryContainer.toArgb())
            })
            .usePlugin(object : AbstractMarkwonPlugin() {
                override fun configureTheme(builder: MarkwonTheme.Builder) {
                    builder.blockMargin((metrics.density * 17).toInt())
                        .blockQuoteColor(colors.tertiary.toArgb())
                        .listItemColor(colors.primary.toArgb())
                        .codeTextColor(colors.tertiary.toArgb())
                        .codeBlockTextColor(colors.onSurface.toArgb())
                        .codeBackgroundColor(colors.surfaceContainerHigh.toArgb())
                        .codeBlockBackgroundColor(colors.surface.toArgb())
                        .headingTextSizeMultipliers(floatArrayOf(1.24f, 1.16f, 1.10f, 1.05f, 1f, 1f))
                        .headingBreakHeight(0)
                }
                override fun configureVisitor(builder: MarkwonVisitor.Builder) {
                    // Retain link captions without navigating or fetching third-party images.
                    builder.on(Link::class.java) { visitor, node -> visitor.visitChildren(node) }
                    builder.on(MarkdownText::class.java) { visitor, node -> visitor.builder().append(node.literal.replace(url, "")) }
                }
            }).build()
        fontSize = size
        cached = renderer
        return renderer
    }
}

internal fun TextView.showAnswer(value: String) {
    if (tag == value) return
    tag = value
    AnswerRenderer.get(context).setMarkdown(this, normalizeMath(value))
    movementMethod = null
    isFocusable = false
    isClickable = false
    isLongClickable = false
}

@Composable
internal fun AnswerText(value: String, modifier: Modifier = Modifier, size: Int = 15,
    color: Color = MaterialTheme.colorScheme.onSurface, bold: Boolean = false) {
    AndroidView(modifier = modifier.fillMaxWidth(), factory = { context ->
        TextView(context).apply {
            includeFontPadding = false
            setLineSpacing(2f * resources.displayMetrics.density, 1f)
        }
    }, update = { view ->
        view.textSize = size.toFloat()
        view.setTextColor(color.toArgb())
        view.setTypeface(null, if (bold) Typeface.BOLD else Typeface.NORMAL)
        view.showAnswer(value)
    })
}

@Composable
internal fun AnswerPicture(api: Api, session: String, question: String) {
    var picture by remember(api, session, question) { mutableStateOf<Bitmap?>(null) }
    var retry by remember { mutableIntStateOf(0) }
    var failed by remember { mutableStateOf(false) }
    var open by remember { mutableStateOf(false) }
    LaunchedEffect(api, session, question, retry) {
        failed = false
        try { picture = api.illustration(session, question) }
        catch (e: CancellationException) { throw e }
        catch (_: Exception) { failed = true }
    }
    val bitmap = picture
    if (failed) TextButton(onClick = { retry++ }) { Text("Загрузить картинку ещё раз") }
    else if (bitmap == null) LinearProgressIndicator(Modifier.fillMaxWidth())
    else {
        Image(bitmap.asImageBitmap(), "Увеличить иллюстрацию",
            Modifier.fillMaxWidth().heightIn(max = 180.dp).clip(RoundedCornerShape(10.dp)).clickable { open = true })
        if (open) Dialog(onDismissRequest = { open = false }, properties = DialogProperties(usePlatformDefaultWidth = false)) {
            var zoom by remember { mutableFloatStateOf(1f) }
            var offset by remember { mutableStateOf(Offset.Zero) }
            BoxWithConstraints(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.surface)) {
                val width = constraints.maxWidth
                val height = constraints.maxHeight
                val fit = minOf(width.toFloat() / bitmap.width, height.toFloat() / bitmap.height)
                val transform = rememberTransformableState { scale, pan, _ ->
                    zoom = (zoom * scale).coerceIn(1f, 5f)
                    val dx = (bitmap.width * fit * zoom - width).coerceAtLeast(0f) / 2
                    val dy = (bitmap.height * fit * zoom - height).coerceAtLeast(0f) / 2
                    offset = Offset((offset.x + pan.x).coerceIn(-dx, dx), (offset.y + pan.y).coerceIn(-dy, dy))
                }
                Image(bitmap.asImageBitmap(), "Иллюстрация к ответу",
                    Modifier.fillMaxSize().transformable(transform).graphicsLayer {
                        scaleX = zoom
                        scaleY = zoom
                        translationX = offset.x
                        translationY = offset.y
                    })
                FilledTonalButton(onClick = { open = false }, modifier = Modifier.align(Alignment.TopEnd).padding(12.dp)) {
                    Text("Закрыть")
                }
            }
        }
    }
}
