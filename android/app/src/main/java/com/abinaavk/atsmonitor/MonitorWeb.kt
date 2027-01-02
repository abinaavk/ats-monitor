package com.abinaavk.atsmonitor

import android.annotation.SuppressLint
import android.content.Intent
import android.graphics.Bitmap
import android.net.Uri
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.RenderProcessGoneDetail
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.compose.BackHandler
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import com.abinaavk.atsmonitor.core.MonitorClient
import com.abinaavk.atsmonitor.core.Navigation
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * The full Monitor, exactly as on the web: every page, the terminal, Docker, logs, AI sessions and settings. The app signs
 * the web view in with its own session (the same cookies the browser uses), keeps navigation on the Monitor, opens
 * other links in the phone's browser, and hands back to the lock screen when the Monitor asks for sign-in.
 */
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun MonitorWeb(
    client: MonitorClient, sessionId: Int, startPath: String?, onSignInNeeded: () -> Unit, onLeave: () -> Unit, say: (String) -> Unit,
    onPageMenu: (Boolean) -> Unit, onOpen: (String) -> Unit, modifier: Modifier = Modifier,
) {
    val address = client.address
    val webHolder = remember { mutableStateOf<WebView?>(null) }
    val pendingUpload = remember { mutableStateOf<ValueCallback<Array<Uri>>?>(null) }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.GetMultipleContents()) { uris ->
        pendingUpload.value?.onReceiveValue(uris.toTypedArray())
        pendingUpload.value = null
    }

    // The page saves logs and recovery keys as files. A web view cannot download what a page made itself, so the page hands it over (atsSaveFile).
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val pendingSave = remember { mutableStateOf<String?>(null) }
    val saver = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/octet-stream")) { uri ->
        val text = pendingSave.value
        pendingSave.value = null
        if (uri != null && text != null) scope.launch {
            val saved = withContext(Dispatchers.IO) {
                runCatching { context.contentResolver.openOutputStream(uri, "wt")!!.use { it.write(text.toByteArray(Charsets.UTF_8)) } }.isSuccess
            }
            say(if (saved) "Saved." else "The file could not be saved. Try another folder.")
        }
    }
    // Android may end the web view's own process when memory is short. Without an answer to that it ends the whole app.
    val restarts = remember { mutableIntStateOf(0) }

    key(restarts.intValue) { AndroidView(modifier = modifier, onRelease = { it.destroy() }, factory = { context ->
        WebView(context).apply {
            // Without a height of its own the page is told that the screen is 0 high, and everything sized by it (More, a service, every dialog) is a line.
            layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
            settings.javaScriptEnabled = true                 // the Monitor is a JavaScript app
            settings.domStorageEnabled = true                 // themes, selected server and tab are kept in localStorage
            settings.allowFileAccess = false
            settings.allowContentAccess = false
            settings.mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            settings.userAgentString = settings.userAgentString + " ATSMonitorApp/1"
            CookieManager.getInstance().setAcceptCookie(true)
            CookieManager.getInstance().setAcceptThirdPartyCookies(this, false)
            var hasMenu = false                                // whether the page that is open said that its menu leads to the app's own screens
            webViewClient = object : WebViewClient() {
                override fun onPageStarted(view: WebView, url: String, favicon: Bitmap?) { hasMenu = false }

                override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                    if (request.isForMainFrame) onPageMenu(false)          // no page, no menu of its own
                }

                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                    val url = request.url.toString()
                    if (Navigation.isSignInPage(address, url)) { onSignInNeeded(); return true }
                    if (Navigation.staysInApp(address, url)) return false
                    runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, request.url)) }
                    return true
                }

                override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, errorResponse: WebResourceResponse) {
                    if (!request.isForMainFrame) return
                    if (errorResponse.statusCode == 401) onSignInNeeded() else onPageMenu(false)
                }

                override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                    webHolder.value = null
                    restarts.intValue += 1                     // a new web view, which loads the Monitor again
                    return true
                }

                override fun onPageFinished(view: WebView, url: String) {
                    if (Navigation.isSignInPage(address, url)) onSignInNeeded()
                    if (!hasMenu) onPageMenu(false)            // an older Monitor, whose page does not know the app's screens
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
            addJavascriptInterface(PageBridge(
                save = { name, text -> post { pendingSave.value = text; runCatching { saver.launch(name) }.onFailure { say("This phone has no app to save files with.") } } },
                menu = { post { hasMenu = true; onPageMenu(true) } },
                show = { screen -> post { onOpen(screen) } },
            ), "ATSApp")
            webHolder.value = this
        }
    }) }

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
}

/**
 * What the Monitor's pages may ask of the app, and nothing else: to save a text as a file, where the person then chooses the place, and to
 * open one of the app's own screens. A page whose menu has those screens says so, and the app then shows no second bar under it.
 */
private class PageBridge(private val save: (String, String) -> Unit, private val menu: () -> Unit, private val show: (String) -> Unit) {
    @JavascriptInterface
    fun saveFile(name: String, type: String, text: String) = save(name.replace(Regex("[^A-Za-z0-9._ -]"), "-").takeLast(120), text)

    @JavascriptInterface
    fun hasMenu() = menu()

    @JavascriptInterface
    fun open(screen: String) = show(screen)
}
