package io.github.musika.mobile.playback

import kotlin.random.Random
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class QueueStateMachineTest {

    private val items = listOf("a", "b", "c", "d")

    private fun machine(
        startIndex: Int = 0,
        shuffle: Boolean = false,
        repeat: RepeatMode = RepeatMode.OFF,
        seed: Int = 7,
    ) = QueueStateMachine(
        items = items,
        startIndex = startIndex,
        shuffle = shuffle,
        repeat = repeat,
        random = Random(seed),
    )

    @Test
    fun `queue keeps supplied order and start index`() {
        val queue = machine(startIndex = 2)
        assertEquals(items, queue.playOrderIds)
        assertEquals("c", queue.currentId)
        assertEquals(2, queue.currentPosition)
    }

    @Test
    fun `start index is clamped into range`() {
        val high = QueueStateMachine(items, startIndex = 99)
        assertEquals(3, high.currentPosition)

        val negative = QueueStateMachine(items, startIndex = -5)
        assertEquals(0, negative.currentPosition)
    }

    @Test
    fun `next advances and stops at the end without repeat`() {
        val queue = machine(startIndex = 2)
        assertEquals(3, queue.nextIndex())
        assertEquals(3, queue.moveNext())
        assertEquals("d", queue.currentId)
        assertEquals(-1, queue.nextIndex())
        assertEquals(-1, queue.moveNext())
        assertEquals("d", queue.currentId)
    }

    @Test
    fun `next wraps at the end with repeat all`() {
        val queue = machine(startIndex = 3, repeat = RepeatMode.ALL)
        assertEquals(0, queue.nextIndex())
        assertEquals(0, queue.moveNext())
        assertEquals("a", queue.currentId)
    }

    @Test
    fun `next repeats the current item with repeat one`() {
        val queue = machine(startIndex = 1, repeat = RepeatMode.ONE)
        assertEquals(1, queue.nextIndex())
        assertEquals(1, queue.moveNext())
        assertEquals("b", queue.currentId)
    }

    @Test
    fun `previous moves back and stops at the first item without repeat`() {
        val queue = machine(startIndex = 2)
        assertEquals(1, queue.previousIndex())
        assertEquals(1, queue.movePrevious())
        assertEquals("b", queue.currentId)

        queue.seekTo(0)
        assertEquals(0, queue.previousIndex())
        assertEquals(0, queue.movePrevious())
        assertEquals("a", queue.currentId)
    }

    @Test
    fun `previous wraps to the end with repeat all`() {
        val queue = machine(startIndex = 0, repeat = RepeatMode.ALL)
        assertEquals(3, queue.previousIndex())
        assertEquals(3, queue.movePrevious())
        assertEquals("d", queue.currentId)
    }

    @Test
    fun `repeat mode cycles off all one`() {
        val queue = machine()
        assertEquals(RepeatMode.OFF, queue.repeatMode)
        assertEquals(RepeatMode.ALL, queue.cycleRepeat())
        assertEquals(RepeatMode.ONE, queue.cycleRepeat())
        assertEquals(RepeatMode.OFF, queue.cycleRepeat())
    }

    @Test
    fun `turning shuffle on keeps the current item first and keeps every item`() {
        val queue = machine(startIndex = 2)
        queue.setShuffle(true)

        assertTrue(queue.shuffleEnabled)
        assertEquals(0, queue.currentPosition)
        assertEquals("c", queue.currentId)
        assertEquals(items.toSet(), queue.playOrderIds.toSet())
        assertEquals(items.size, queue.playOrderIds.size)
    }

    @Test
    fun `shuffle actually reorders the remaining items`() {
        val queue = machine(startIndex = 0)
        queue.setShuffle(true)

        assertEquals("a", queue.currentId)
        assertNotEquals(items, queue.playOrderIds)
    }

    @Test
    fun `shuffle is deterministic for the same seed`() {
        val first = machine(startIndex = 1, seed = 99)
        val second = machine(startIndex = 1, seed = 99)
        first.setShuffle(true)
        second.setShuffle(true)

        assertEquals(first.playOrderIds, second.playOrderIds)
    }

    @Test
    fun `turning shuffle off restores the original order at the current item`() {
        val queue = machine(startIndex = 2)
        queue.setShuffle(true)
        queue.moveNext()
        val current = queue.currentId

        queue.setShuffle(false)

        assertFalse(queue.shuffleEnabled)
        assertEquals(items, queue.playOrderIds)
        assertEquals(current, queue.currentId)
        assertEquals(items.indexOf(current), queue.currentPosition)
    }

    @Test
    fun `shuffled next follows the shuffled order`() {
        val queue = machine(startIndex = 0)
        queue.setShuffle(true)
        val expected = queue.playOrderIds[1]

        queue.moveNext()

        assertEquals(expected, queue.currentId)
    }

    @Test
    fun `setQueue rebuilds the order and honours shuffle`() {
        val queue = machine(startIndex = 0, shuffle = true)
        queue.setQueue(listOf("x", "y", "z"), startIndex = 1)

        assertEquals("y", queue.currentId)
        assertEquals(setOf("x", "y", "z"), queue.playOrderIds.toSet())
        assertEquals(3, queue.size)
    }

    @Test
    fun `empty queue is inert`() {
        val queue = QueueStateMachine(emptyList())
        assertTrue(queue.isEmpty)
        assertEquals(-1, queue.nextIndex())
        assertEquals(-1, queue.previousIndex())
        assertEquals(-1, queue.moveNext())
        assertFalse(queue.seekTo(0))
        queue.setShuffle(true)
        assertTrue(queue.isEmpty)
    }

    @Test
    fun `single item repeat all keeps returning the same index`() {
        val queue = QueueStateMachine(listOf("only"), repeat = RepeatMode.ALL)
        assertEquals(0, queue.nextIndex())
        assertEquals(0, queue.previousIndex())
        assertEquals("only", queue.currentId)
    }
}
