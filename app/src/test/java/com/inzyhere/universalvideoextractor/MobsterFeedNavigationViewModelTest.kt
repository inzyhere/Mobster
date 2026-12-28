package com.inzyhere.universalvideoextractor

import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test

class MobsterFeedNavigationViewModelTest {
    @Test fun cacheInstanceSurvivesRebindAndIdentityChangeRetiresOldMemory() {
        val vm=MobsterFeedNavigationViewModel()
        val first=MobsterFeedNavigationViewModel.Identity("viewer",null,1)
        var creations=0
        fun create()=MobsterFeedNavigationCache(now={100L}).also { creations++ }
        val cache=vm.bind(first,::create)
        cache.write("home","cached")
        assertSame(cache,vm.bind(first,::create))
        assertEquals("cached",vm.bind(first,::create).read("home",String::class.java))
        assertEquals(1,creations)
        val second=vm.bind(first.copy(generation=2),::create)
        assertNotSame(cache,second)
        assertNull(second.read("home",String::class.java))
        assertNull(cache.read("home",String::class.java))
    }
    @Test fun staleSessionCannotReadWriteOrPrepare()=runBlocking {
        var current=true
        var calls=0
        val disk=object:MobsterFeedCheckpointStore {
            override val maxRows=64
            override suspend fun prepare(){ calls++ }
            override fun read(surface:String):MobsterFeedDiskStore.Snapshot?=null
            override fun write(surface:String,snapshot:MobsterFeedDiskStore.Snapshot){}
            override fun clear(surface:String){}
        }
        val cache=MobsterFeedNavigationCache(disk,stillCurrent={current},now={1L})
        cache.prepare(); cache.prepare(); assertEquals(1,calls)
        assertTrue(cache.prepared)
        cache.write("home","visible")
        current=false
        cache.write("home","unsafe")
        assertNull(cache.read("home",String::class.java))
    }
}
