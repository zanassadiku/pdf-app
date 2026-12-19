package systems.digitalflow.convertly;

import android.app.DownloadManager;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.webkit.URLUtil;
import android.webkit.WebView;
import android.widget.Toast;
import androidx.activity.OnBackPressedCallback;
import com.getcapacitor.BridgeActivity;
import java.util.Objects;

public class MainActivity extends BridgeActivity {

    @Override
    public void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        WebView webView = getBridge().getWebView();

        // A WebView ignores downloads unless the app handles them. Hand ONLY the server's own
        // conversion results to the system DownloadManager (no storage permission needed);
        // any other download URL is dropped, so a page cannot make the app fetch arbitrary files.
        webView.setDownloadListener((url, userAgent, contentDisposition, mimeType, length) -> {
            Uri target = Uri.parse(url);
            Uri page = Uri.parse(Objects.toString(webView.getUrl(), ""));
            String path = target.getPath();
            boolean sameOrigin = target.getScheme() != null && target.getHost() != null
                && target.getScheme().equals(page.getScheme())
                && target.getHost().equals(page.getHost())
                && target.getPort() == page.getPort();
            if (!sameOrigin || path == null || !path.startsWith("/api/jobs/")) return;

            try {
                DownloadManager manager = (DownloadManager) getSystemService(DOWNLOAD_SERVICE);
                if (manager == null) {
                    Toast.makeText(this, "Couldn\u2019t save the file to Downloads.", Toast.LENGTH_LONG).show();
                    return;
                }
                DownloadManager.Request request = new DownloadManager.Request(target)
                    .setMimeType(mimeType)
                    .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                    .setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS,
                        plainFileName(URLUtil.guessFileName(url, contentDisposition, mimeType)));
                request.addRequestHeader("User-Agent", userAgent);
                manager.enqueue(request);
                Toast.makeText(this, "Downloading to Downloads\u2026", Toast.LENGTH_SHORT).show();
            } catch (SecurityException | IllegalStateException | IllegalArgumentException e) {
                // e.g. Downloads folder unavailable: tell the user instead of crashing the app.
                Toast.makeText(this, "Couldn\u2019t save the file to Downloads.", Toast.LENGTH_LONG).show();
            }
        });

        // Capacitor core does not handle Back: step back through the web app's history, then leave.
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override
            public void handleOnBackPressed() {
                if (webView.canGoBack()) webView.goBack();
                else finish();
            }
        });
    }

    /** Keep only the last path segment and strip leading dots, so the name cannot leave Downloads. */
    static String plainFileName(String name) {
        String base = name.replaceAll(".*[/\\\\]", "").replaceAll("^\\.+", "").trim();
        return base.isEmpty() ? "convertly-download" : base;
    }
}
