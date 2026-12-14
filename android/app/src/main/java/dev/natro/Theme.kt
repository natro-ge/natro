package dev.natro

import androidx.compose.foundation.background
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.ReadOnlyComposable
import androidx.compose.runtime.remember
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

/** The app's colors: Ink, below. */
@Immutable
data class Palette(
    val dark: Boolean,
    val background: Color,
    /** Cards and Natro's chat bubbles. */
    val surface: Color,
    /** The text field, the folded-out details, quieter buttons. */
    val raised: Color,
    val line: Color,
    val text: Color,
    val muted: Color,
    val faint: Color,
    val accent: Color,
    val onAccent: Color,
    /** The accent as text: the signal blue. */
    val accentText: Color,
    /** The owner's chat bubbles. */
    val mine: Color,
    val onMine: Color,
    val danger: Color,
    val warning: Color,
)

/** The signal blue: what waits on him (a question, a kept request), and links. */
val SIGNAL = Color(0xFF2E5C99)
/** Its wash, behind what waits on him. */
val WASH = Color(0xFFEEF3FA)
/** Ink's lines around cards and Natro's bubbles. */
val INK_LINE = 1.5.dp

/** Ink (the design "Natro in Ink: the real screens"): paper white, black ink, one blue for what waits on him. Light only. */
private val Ink = Palette(
    dark = false,
    background = Color(0xFFFFFFFF),
    surface = Color(0xFFFFFFFF),
    raised = Color(0xFFF3F4F6),
    line = Color(0xFFD9DCE1),
    text = Color(0xFF000000),
    muted = Color(0xFF6B6F76),
    faint = Color(0xFF9AA0A8),
    accent = Color(0xFF000000),
    onAccent = Color(0xFFFFFFFF),
    accentText = SIGNAL,
    mine = Color(0xFF000000),
    onMine = Color(0xFFFFFFFF),
    danger = Color(0xFFB3261E),
    warning = SIGNAL,
)

private val LocalPalette = staticCompositionLocalOf { Ink }

val palette: Palette
    @Composable @ReadOnlyComposable get() = LocalPalette.current

@Composable
fun NatroTheme(content: @Composable () -> Unit) {
    val colors = Ink
    val scheme = lightColorScheme(primary = colors.accent, onPrimary = colors.onAccent, background = colors.background,
        onBackground = colors.text, surface = colors.background, onSurface = colors.text,
        surfaceContainerHigh = colors.surface, onSurfaceVariant = colors.muted, outline = colors.line, error = colors.danger)
    MaterialTheme(colorScheme = scheme) {
        CompositionLocalProvider(LocalPalette provides colors, content = content)
    }
}

/** What Natro draws over other apps (AssistantChat): the same Ink, on white sheets that don't see through. */
@Composable
fun GlassTheme(content: @Composable () -> Unit) {
    NatroTheme(content)
}

/** The latest non-null value, kept for content that animates away after the value became null. */
@Composable
fun <T : Any> rememberLast(value: T?): T? {
    val last = remember { arrayOfNulls<Any>(1) }
    if (value != null) last[0] = value
    @Suppress("UNCHECKED_CAST")
    return last[0] as T?
}

/** Natro's mark in Ink: a black dot. */
@Composable
fun Logo(size: Dp, modifier: Modifier = Modifier) {
    Box(modifier.size(size), contentAlignment = Alignment.Center) {
        Box(Modifier.size(size * 0.4f).clip(CircleShape).background(Color.Black))
    }
}
