package com.example.agrikey

import android.app.ActivityManager
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "agrikey/media")
            .setMethodCallHandler { call, result ->
                if (call.method != "singlePlayer") {
                    result.notImplemented()
                    return@setMethodCallHandler
                }
                val manager = getSystemService(ACTIVITY_SERVICE) as ActivityManager
                val memory = ActivityManager.MemoryInfo()
                manager.getMemoryInfo(memory)
                result.success(manager.isLowRamDevice || memory.lowMemory ||
                    memory.totalMem <= 2L * 1024 * 1024 * 1024)
            }
    }
}
