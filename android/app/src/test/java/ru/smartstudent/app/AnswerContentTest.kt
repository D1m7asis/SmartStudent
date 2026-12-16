package ru.smartstudent.app

import org.junit.Assert.assertEquals
import org.junit.Test

class AnswerContentTest {
    @Test fun acceptsBothMathDelimitersAndPreservesOrdinaryMarkdown() {
        assertEquals("**Ответ** \$\$x^2\$\$", normalizeMath("**Ответ** \$x^2\$"))
        assertEquals("При \$\$a+b\$\$.", normalizeMath("При \\(a+b\\)."))
        val formula = "\\frac{a}{b}"
        val block = "\$\$\n$formula\n\$\$"
        assertEquals(block, normalizeMath("\\[$formula\\]"))
        assertEquals(block, normalizeMath("\$\$$formula\$\$"))
        assertEquals(block, normalizeMath(block))
    }

    @Test fun codeEscapesAndLiteralCurrencyAreNotMath() {
        val code = "`\$x\$` и \\\$3\n\n```sql\nSELECT '\$tag\$';\n```"
        assertEquals(code, normalizeMath(code))
        assertEquals("Цена \$5 и \$10", normalizeMath("Цена \$5 и \$10"))
        assertEquals("Одна \$скобка", normalizeMath("Одна \$скобка"))
    }

    @Test fun formulaDefinitionsAndLargeExpressionsStayLiteral() {
        assertEquals("\\\$\\newcommand{\\x}{a}\\\$", normalizeMath("\$\\newcommand{\\x}{a}\$"))
        val long = "x".repeat(1201)
        assertEquals("`$long`", normalizeMath("\$$long\$"))
    }
}
