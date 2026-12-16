package ru.smartstudent.app

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.*
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

internal val StudentColors = darkColorScheme(
    background = Color(0xFF0D1014), surface = Color(0xFF0D1014),
    surfaceContainerLow = Color(0xFF161C23), surfaceContainer = Color(0xFF1B232D),
    surfaceContainerHigh = Color(0xFF212D3B), surfaceContainerHighest = Color(0xFF303B48),
    onSurface = Color(0xFFF8F9F7), onBackground = Color(0xFFF8F9F7),
    onSurfaceVariant = Color(0xFFB4C2D0), outline = Color(0xFF8597A8), outlineVariant = Color(0xFF354353),
    primary = Color(0xFF85C6FF), onPrimary = Color(0xFF0B1926),
    primaryContainer = Color(0xFF193D60), onPrimaryContainer = Color(0xFFD7EDFF),
    secondaryContainer = Color(0xFF213345), onSecondaryContainer = Color(0xFFD4E9FF),
    tertiary = Color(0xFF65E0B5), error = Color(0xFFFF969E)
)

@Composable
internal fun statusColor(status: String): Color {
    val colors = MaterialTheme.colorScheme
    return when {
        status.contains("не на связи") || status.startsWith("Нет связи") -> colors.error
        status == "Слушаю лекцию" || status.startsWith("Чат Codex на связи") -> colors.tertiary
        else -> colors.onSurfaceVariant
    }
}

internal enum class Mark(val path: String) {
    Wave("M3 10V14 M7.5 6V18 M12 3V21 M16.5 8V16 M21 10V14"),
    Mic("M8 6a4 4 0 0 1 8 0v6a4 4 0 0 1 -8 0Z M5 11v1a7 7 0 0 0 14 0v-1 M12 19V22"),
    Server("M3 7H12 M16 7H21 M3 17H7 M11 17H21 M12 7a2 2 0 1 0 4 0a2 2 0 1 0 -4 0 M7 17a2 2 0 1 0 4 0a2 2 0 1 0 -4 0"),
    Down("M6 9L12 15L18 9"),
    Bubble("M6 4H18Q21 4 21 7V15Q21 18 18 18H10L4 22V17Q3 16 3 15V7Q3 4 6 4Z M8 9H16 M8 13H13"),
    Window("M5 4H19Q22 4 22 7V17Q22 20 19 20H5Q2 20 2 17V7Q2 4 5 4Z M12 11H19V17H12Z"),
    Spark("M10 3Q11 11 19 12Q11 13 10 21Q9 13 1 12Q9 11 10 3Z M19 2V8 M16 5H22"),
    Pen("M4 16L16 4Q18 2 20 4Q22 6 20 8L8 20L3 21Z M14 6L18 10"),
    Close("M6 6L18 18 M6 18L18 6"),
    Send("M12 20V4 M5 11L12 4L19 11")
}

@Composable
internal fun Glyph(mark: Mark, size: Int = 18, tint: Color = LocalContentColor.current) {
    val path = remember(mark) { PathParser().parsePathString(mark.path).toPath() }
    Canvas(Modifier.size(size.dp)) {
        scale(this.size.width / 24f, pivot = Offset.Zero) {
            drawPath(path, tint, style = Stroke(if (mark == Mark.Wave) 2.4f else 1.8f,
                cap = StrokeCap.Round, join = StrokeJoin.Round))
        }
    }
}

@Composable
internal fun ActionButton(label: String, mark: Mark, enabled: Boolean, modifier: Modifier = Modifier, onClick: () -> Unit) {
    val shape = RoundedCornerShape(15.dp)
    Button(onClick = onClick, enabled = enabled, shape = shape,
        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 8.dp),
        modifier = modifier.heightIn(min = 48.dp),
        colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.primary)) {
        Glyph(mark, 19)
        Spacer(Modifier.width(8.dp))
        Text(label, fontSize = 14.sp, fontWeight = FontWeight.Bold)
    }
}

@Composable
internal fun MicArtwork(modifier: Modifier) {
    Box(modifier, contentAlignment = Alignment.Center) {
        Canvas(Modifier.fillMaxSize()) {
            val unit = minOf(size.width / 350f, size.height / 108f)
            val levels = listOf(9, 19, 12, 28, 41, 23, 14, 32, 19, 9, 14, 7, 3)
            for (side in listOf(-1, 1)) {
                levels.forEachIndexed { index, level ->
                    val x = center.x + side * (53 + index * 10) * unit
                    val dy = level * unit
                    val ink = if (index < 6) Color(0xFF83C5FF) else Color(0xFF4276A3)
                    drawLine(ink, Offset(x, center.y - dy), Offset(x, center.y + dy),
                        5f * unit, StrokeCap.Round)
                }
            }
            scale(unit, pivot = center) {
                val tile = Path().apply {
                    moveTo(center.x - 38, center.y - 22)
                    lineTo(center.x - 22, center.y - 38)
                    lineTo(center.x + 38, center.y - 38)
                    lineTo(center.x + 38, center.y + 22)
                    lineTo(center.x + 22, center.y + 38)
                    lineTo(center.x - 38, center.y + 38)
                    close()
                }
                drawPath(tile, Color(0xFFFF632F))
            }
        }
        Glyph(Mark.Mic, 34, Color(0xFF101317))
    }
}
