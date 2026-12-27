package com.synclink.android

import android.os.Bundle
import androidx.appcompat.app.AppCompatActivity
import com.synclink.android.databinding.ActivityUserGuideBinding

class UserGuideActivity : AppCompatActivity() {

    private lateinit var binding: ActivityUserGuideBinding

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityUserGuideBinding.inflate(layoutInflater)
        setContentView(binding.root)

        binding.guideBackButton.setOnClickListener { finish() }
    }
}
