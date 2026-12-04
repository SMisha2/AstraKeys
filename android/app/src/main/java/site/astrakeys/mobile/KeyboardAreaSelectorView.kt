package site.astrakeys.mobile

import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.RectF
import android.graphics.Typeface
import android.view.MotionEvent
import android.view.View
import android.widget.Toast
import kotlin.math.max
import kotlin.math.min

/**
 * Full-screen drag selector. The user draws one rectangle around the visible
 * C2-C7 piano. The app maps the standard key pattern from geometry only.
 */
internal class KeyboardAreaSelectorView(
    context: Context,
    private val onAreaSelected: (RectF) -> Unit,
    private val onCancel: () -> Unit
) : View(context) {
    private val density = resources.displayMetrics.density
    private var startX = 0f
    private var startY = 0f
    private var currentX = 0f
    private var currentY = 0f
    private var selecting = false

    private val backdrop = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xC9000000.toInt()
    }
    private val panel = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xF01B2034.toInt()
    }
    private val selectionFill = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0x557A78F5
    }
    private val selectionStroke = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFF9A8CFF.toInt()
        style = Paint.Style.STROKE
        strokeWidth = dp(3f)
    }
    private val titlePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFFFFFFFF.toInt()
        textSize = dp(15f)
        typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
    }
    private val hintPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFFD4D9EA.toInt()
        textSize = dp(12f)
    }
    private val closePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFFFFFFFF.toInt()
        textSize = dp(24f)
        textAlign = Paint.Align.CENTER
        typeface = Typeface.DEFAULT_BOLD
    }

    init {
        isClickable = true
        importantForAccessibility = IMPORTANT_FOR_ACCESSIBILITY_YES
        contentDescription = "Обведите всю клавиатуру от C2 до C7 прямоугольником"
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        canvas.drawRect(0f, 0f, width.toFloat(), height.toFloat(), backdrop)

        val header = RectF(dp(12f), dp(34f), width - dp(12f), dp(118f))
        canvas.drawRoundRect(header, dp(18f), dp(18f), panel)
        canvas.drawText("ВЫДЕЛИ ОБЛАСТЬ ПИАНИНО", dp(26f), dp(64f), titlePaint)
        canvas.drawText("Обведи все клавиши от C2 до C7", dp(26f), dp(88f), hintPaint)
        canvas.drawText("×", width - dp(42f), dp(76f), closePaint)

        if (selecting) {
            val rect = RectF(
                min(startX, currentX),
                min(startY, currentY),
                max(startX, currentX),
                max(startY, currentY)
            )
            canvas.drawRoundRect(rect, dp(8f), dp(8f), selectionFill)
            canvas.drawRoundRect(rect, dp(8f), dp(8f), selectionStroke)
            val labelY = (rect.top - dp(10f)).coerceAtLeast(dp(138f))
            canvas.drawText(
                "${(rect.width() / density).toInt()} × ${(rect.height() / density).toInt()} dp",
                rect.left,
                labelY,
                hintPaint
            )
        } else {
            canvas.drawText("Проведи пальцем от одного угла к противоположному", dp(18f), dp(146f), hintPaint)
        }
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                if (event.y <= dp(118f) && event.x >= width - dp(82f)) {
                    onCancel()
                    return true
                }
                startX = event.x
                startY = event.y
                currentX = event.x
                currentY = event.y
                selecting = true
                invalidate()
                return true
            }
            MotionEvent.ACTION_MOVE -> {
                if (!selecting) return true
                currentX = event.x
                currentY = event.y
                invalidate()
                return true
            }
            MotionEvent.ACTION_UP -> {
                if (!selecting) return true
                currentX = event.x
                currentY = event.y
                selecting = false
                val rect = RectF(
                    min(startX, currentX),
                    min(startY, currentY),
                    max(startX, currentX),
                    max(startY, currentY)
                )
                if (rect.width() < dp(120f) || rect.height() < dp(36f)) {
                    Toast.makeText(
                        context,
                        "Выдели всю ширину клавиатуры C2–C7",
                        Toast.LENGTH_LONG
                    ).show()
                    invalidate()
                    return true
                }
                onAreaSelected(rect)
                return true
            }
            MotionEvent.ACTION_CANCEL -> {
                selecting = false
                invalidate()
                return true
            }
        }
        return true
    }

    private fun dp(value: Float): Float = value * density
}
