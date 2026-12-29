package com.abinaavk.atsmonitor

import android.annotation.SuppressLint
import android.content.Intent
import android.net.Uri
import android.webkit.CookieManager
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.compose.BackHandler
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.viewinterop.AndroidView
import com.abinaavk.atsmonitor.core.MonitorClient
import com.abinaavk.atsmonitor.core.Navigation

/**
 * The full Monitor, exactly as on the web: every page, the terminal, Docker, logs, AI sessions and settings. The app signs
 * the web view in with its own session (the same cookies the browser uses), keeps navigation on the Monitor, opens
 * other links in the phone's browser, and hands back to the lock screen when the Monitor asks for sign-in.
 */
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun MonitorWeb(client: MonitorClient, sessionId: Int, startPath: String?, onSignInNeeded: () -> Unit, onLeave: () -> Unit, modifier: Modifier = Modifier) {
    val address = client.address
    val webHolder = remember { mutableStateOf<WebView?>(null) }
    val pendingUpload = remember { mutableStateOf<ValueCallback<Array<Uri>>?>(null) }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.GetMultipleContents()) { uris ->
        pendingUpload.value?.onReceiveValue(uris.toTypedArray())
        pendingUpload.value = null
    }

    AndroidView(modifier = modifier, factory = { context ->
        WebView(context).apply {
            settings.javaScriptEnabled = true                 // the Monitor is a JavaScript app
            settings.domStorageEnabled = true                 // themes, selected server and tab are kept in localStorage
            settings.allowFileAccess = false
            settings.allowContentAccess = false
            settings.mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            settings.userAgentString = settings.userAgentString + " ATSMonitorApp/1"
            CookieManager.getInstance().setAcceptCookie(true)
            CookieManager.getInstance().setAcceptThirdPartyCookies(this, false)
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                    val url = request.url.toString()
                    if (Navigation.isSignInPage(address, url)) { onSignInNeeded(); return true }
                    if (Navigation.staysInApp(address, url)) return false
                    runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, request.url)) }
                    return true
                }

                override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, errorResponse: WebResourceResponse) {
                    if (request.isForMainFrame && errorResponse.statusCode == 401) onSignInNeeded()
                }

                override fun onPageFinished(view: WebView, url: String) {
                    if (Navigation.isSignInPage(address, url)) onSignInNeeded()
                }
            }
            webChromeClient = object : WebChromeClient() {
                override fun onShowFileChooser(view: WebView, callback: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
                    pendingUpload.value?.onReceiveValue(null)
                    pendingUpload.value = callback
                    picker.launch(params.acceptTypes.firstOrNull()?.takeIf { it.isNotBlank() } ?: "*/*")
                    return true
                }
            }
            webHolder.value = this
        }
    })

    // A new session (unlock, sign-in): put its cookies in the web view and load the Monitor.
    LaunchedEffect(sessionId, webHolder.value) {
        val web = webHolder.value ?: return@LaunchedEffect
        if (client.session == null) return@LaunchedEffect       // lock off, cold start: the silent sign-in is on its way
        val cookies = CookieManager.getInstance()
        client.webCookies().forEach { cookies.setCookie(address.origin, it) }
        cookies.flush()
        web.loadUrl(address.url(startPath ?: "/"))
    }

    BackHandler {
        val web = webHolder.value
        if (web != null && web.canGoBack()) web.goBack() else onLeave()
    }

    DisposableEffect(Unit) {
        onDispose { webHolder.value?.destroy() }
    }
}
