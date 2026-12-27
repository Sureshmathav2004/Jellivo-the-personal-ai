package com.personalai

import android.Manifest.permission.RECORD_AUDIO
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager.PERMISSION_GRANTED
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.security.NetworkSecurityPolicy
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.view.inputmethod.EditorInfo
import android.webkit.JavascriptInterface
import android.webkit.PermissionRequest
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning

/** Shows the page that the laptop has for phones (the web folder), and adds what a page can't do: pairing, and talking while the phone is locked. */
class MainActivity : Activity() {
    private val saved by lazy { getSharedPreferences("laptop", MODE_PRIVATE) }
    private val root by lazy { FrameLayout(this) }
    private var page: WebView? = null
    private var asking: PermissionRequest? = null

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        root.setOnApplyWindowInsetsListener { view, insets ->
            val taken = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout() or WindowInsets.Type.ime())
            view.setPadding(taken.left, taken.top, taken.right, taken.bottom)
            WindowInsets.CONSUMED
        }
        setContentView(root)
        saved.getString("link", null)?.let(::open) ?: pair()
    }

    override fun onDestroy() {
        talking(false)
        show(null)
        super.onDestroy()
    }

    private fun show(view: View?) {
        root.removeAllViews()
        page?.destroy()
        page = view as? WebView
        view?.let { root.addView(it) }
    }

    // ---- the laptop's page ----
    /** The link holds the secret that lets this phone in, as in the laptop's code: https://laptop.tailnet.ts.net/#token */
    private fun fits(link: Uri) = !link.host.isNullOrEmpty() && (link.fragment?.length ?: 0) > 20 &&
        (link.scheme == "https" || link.scheme == "http" && NetworkSecurityPolicy.getInstance().isCleartextTrafficPermitted(link.host))

    @SuppressLint("SetJavaScriptEnabled")
    private fun open(link: String) {
        val laptop = Uri.parse(link).host
        val web = WebView(this)
        web.setBackgroundColor(getColor(R.color.night))
        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.settings.mediaPlaybackRequiresUserGesture = false
        web.addJavascriptInterface(Phone(), "jellivoAndroid")
        web.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                if (request.url.host == laptop) return false
                runCatching { startActivity(Intent(Intent.ACTION_VIEW, request.url)) } // another website belongs in the browser
                return true
            }

            override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                if (request.isForMainFrame) view.post { pair("Can’t reach your laptop. Is it awake, is Jellivo running, and is Tailscale on?") }
            }
        }
        web.webChromeClient = object : WebChromeClient() {
            override fun onPermissionRequest(request: PermissionRequest) {
                if (request.origin.host != laptop || PermissionRequest.RESOURCE_AUDIO_CAPTURE !in request.resources) return request.deny()
                asking = request
                if (checkSelfPermission(RECORD_AUDIO) == PERMISSION_GRANTED) mayListen(true) else requestPermissions(arrayOf(RECORD_AUDIO), 1)
            }
        }
        show(web)
        web.loadUrl(link)
    }

    override fun onRequestPermissionsResult(code: Int, asked: Array<String>, answers: IntArray) = mayListen(answers.firstOrNull() == PERMISSION_GRANTED)

    private fun mayListen(yes: Boolean) {
        asking?.run { if (yes) grant(arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE)) else deny() }
        asking = null
    }

    private fun talking(on: Boolean) {
        root.keepScreenOn = on
        val service = Intent(this, Talking::class.java)
        if (on) runCatching { startForegroundService(service) } else stopService(service) // it may not start if you have just left the app
    }

    /** What the page tells this app, see web/app.js. */
    private inner class Phone {
        @JavascriptInterface fun talking(on: Boolean) = runOnUiThread { this@MainActivity.talking(on) }
        @JavascriptInterface fun unpaired() = runOnUiThread {
            saved.edit().remove("link").apply()
            pair("Your laptop disconnected this phone. Scan its code again.")
        }
    }

    // ---- pairing ----
    private fun pair(why: String = "") {
        val gap = (16 * resources.displayMetrics.density).toInt()
        val column = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER_VERTICAL; setPadding(gap, gap, gap, gap) }
        fun text(words: String, size: Float) = TextView(this).apply { text = words; textSize = size; setTextColor(Color.WHITE); setPadding(0, 0, 0, gap); column.addView(this) }
        fun button(words: String, tapped: () -> Unit) = column.addView(Button(this).apply { text = words; isAllCaps = false; setOnClickListener { tapped() } })

        text("Connect to your laptop", 28f)
        text("On the laptop, open Jellivo’s Settings and choose “Show pairing code”. Tailscale must be on, on both devices.", 16f)
        val note = text(why, 16f).apply { accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE }
        fun use(link: String) {
            if (!fits(Uri.parse(link))) { note.text = "That isn’t a pairing code from your laptop."; return }
            saved.edit().putString("link", link).apply()
            open(link)
        }
        saved.getString("link", null)?.let { link -> button("Try again") { open(link) } }
        button("Scan the code") {
            val onlyCodes = GmsBarcodeScannerOptions.Builder().setBarcodeFormats(Barcode.FORMAT_QR_CODE).build()
            GmsBarcodeScanning.getClient(this, onlyCodes).startScan()
                .addOnSuccessListener { use(it.rawValue.orEmpty()) }
                .addOnFailureListener { note.text = "The scanner didn’t start. Paste the link below instead." }
        }
        column.addView(EditText(this).apply {
            hint = "Or paste the link"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            imeOptions = EditorInfo.IME_ACTION_GO
            setOnEditorActionListener { _, _, _ -> use(text.toString().trim()); true }
        })
        show(ScrollView(this).apply { isFillViewport = true; addView(column) })
    }
}
