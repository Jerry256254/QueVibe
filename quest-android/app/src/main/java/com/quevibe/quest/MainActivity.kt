package com.quevibe.quest

import android.app.Activity
import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.ViewGroup
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ListView
import android.widget.TextView
import android.widget.Toast
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONArray
import org.json.JSONObject
import org.webrtc.DataChannel
import org.webrtc.DefaultVideoDecoderFactory
import org.webrtc.DefaultVideoEncoderFactory
import org.webrtc.EglBase
import org.webrtc.IceCandidate
import org.webrtc.MediaConstraints
import org.webrtc.MediaStream
import org.webrtc.MediaStreamTrack
import org.webrtc.PeerConnection
import org.webrtc.PeerConnectionFactory
import org.webrtc.RtpTransceiver
import org.webrtc.SdpObserver
import org.webrtc.SessionDescription
import org.webrtc.SurfaceViewRenderer
import org.webrtc.VideoTrack
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.TimeUnit

/** A PC found via mDNS (_quevibe._tcp). */
class PcInfo(val name: String, val host: String, val port: Int, val monitors: Int) {
    val key: String get() = name + host + port
    override fun toString(): String = "$name ($host:$port, $monitors mon.)"
}

/**
 * QueVibe Quest client: discovers PCs over mDNS, connects over WebSocket
 * signaling, and renders the shared monitors as WebRTC video. On Horizon OS
 * this opens as a window (2D app), not fullscreen.
 */
class MainActivity : Activity() {

    companion object {
        private const val SERVICE_TYPE = "_quevibe._tcp"
    }

    private val main = Handler(Looper.getMainLooper())

    private lateinit var statusText: TextView
    private lateinit var pcList: ListView
    private lateinit var streamBar: LinearLayout
    private lateinit var render: SurfaceViewRenderer

    private var nsd: NsdManager? = null
    private val pcs = ConcurrentHashMap<String, PcInfo>()
    private var adapter: ArrayAdapter<String>? = null

    private val http: OkHttpClient by lazy {
        OkHttpClient.Builder().pingInterval(20, TimeUnit.SECONDS).build()
    }
    private var ws: WebSocket? = null

    // WebRTC state
    private var eglBase: EglBase? = null
    private var factory: PeerConnectionFactory? = null
    private var peer: PeerConnection? = null
    private var pendingStreamCount = 1
    private val tracks = mutableListOf<VideoTrack>()
    private var currentTrack: VideoTrack? = null

    // ---------- lifecycle ----------

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        statusText = findViewById(R.id.status)
        pcList = findViewById(R.id.pcList)
        streamBar = findViewById(R.id.streamBar)
        render = findViewById(R.id.render)

        adapter = ArrayAdapter(this, android.R.layout.simple_list_item_1, mutableListOf())
        pcList.adapter = adapter
        pcList.setOnItemClickListener { _, _, position, _ ->
            val list = sortedPcs()
            if (position < list.size) connectTo(list[position])
        }

        eglBase = EglBase.create()
        render.init(eglBase!!.eglBaseContext, null)
        initFactory()

        nsd = getSystemService(Context.NSD_SERVICE) as NsdManager
        startDiscovery()
    }

    override fun onDestroy() {
        stopDiscovery()
        closePeer()
        ws?.close(1000, null)
        ws = null
        runCatching { render.release() }
        runCatching { factory?.dispose() }
        factory = null
        runCatching { eglBase?.release() }
        eglBase = null
        super.onDestroy()
    }

    private fun post(r: Runnable) = main.post(r)

    // ---------- discovery (mDNS) ----------

    private fun startDiscovery() {
        statusText.text = "Scanning for PCs… ($SERVICE_TYPE)"
        try {
            nsd?.discoverServices(SERVICE_TYPE, NsdManager.PROTOCOL_DNS_SD, discoveryListener)
        } catch (e: Exception) {
            statusText.text = "mDNS failed: ${e.message}"
        }
    }

    private fun stopDiscovery() {
        runCatching { nsd?.stopServiceDiscovery(discoveryListener) }
    }

    private val discoveryListener = object : NsdManager.DiscoveryListener {
        override fun onDiscoveryStarted(serviceType: String?) {}
        override fun onStartDiscoveryFailed(serviceType: String?, errorCode: Int) {
            post { statusText.text = "mDNS start failed ($errorCode)" }
        }
        override fun onServiceFound(serviceInfo: NsdServiceInfo?) {
            // resolve serially; failures are non-fatal
            runCatching { nsd?.resolveService(serviceInfo, resolveListener) }
        }
        override fun onServiceLost(serviceInfo: NsdServiceInfo?) {
            // best effort removal by service name
            pcs.entries.removeIf { it.value.name == serviceInfo?.serviceName }
            post { refreshList() }
        }
        override fun onDiscoveryStopped(serviceType: String?) {}
        override fun onStopDiscoveryFailed(serviceType: String?, errorCode: Int) {}
    }

    private val resolveListener = object : NsdManager.ResolveListener {
        override fun onResolveFailed(info: NsdServiceInfo?, errorCode: Int) {}
        override fun onServiceResolved(info: NsdServiceInfo?) {
            info ?: return
            val host = runCatching { info.host?.hostAddress }.getOrNull() ?: return
            fun attr(key: String): String? =
                runCatching { info.attributes?.get(key)?.toString(Charsets.UTF_8) }.getOrNull()

            val name = attr("name") ?: info.serviceName ?: "PC"
            val lan = attr("lan_ip") ?: host
            val ts = attr("ts_ip")
            val monitors = attr("monitors")?.toIntOrNull() ?: 1
            val pc = PcInfo(name, ts ?: lan, info.port, monitors)
            pcs[pc.key] = pc
            post { refreshList() }
        }
    }

    private fun sortedPcs(): List<PcInfo> = pcs.values.sortedBy { it.name.lowercase() }

    private fun refreshList() {
        val list = sortedPcs()
        val a = adapter ?: return
        a.clear()
        list.forEach { a.add(it.toString()) }
        statusText.text = if (list.isEmpty())
            "No PCs found — check that QueVibe desktop is sharing (LAN or Tailscale)."
        else
            "Found ${list.size} PC(s) — tap to connect"
    }

    // ---------- signaling (WebSocket) ----------

    private fun connectTo(pc: PcInfo) {
        closePeer()
        tracks.clear()
        streamBar.removeAllViews()
        statusText.text = "Connecting to ${pc.host}:${pc.port}…"
        val url = "ws://${pc.host}:${pc.port}/ws"
        val request = Request.Builder().url(url).build()
        ws = http.newWebSocket(request, SignalListener(pc))
    }

    private fun send(payload: JSONObject) {
        try {
            ws?.send(payload.toString())
        } catch (_: Exception) {
        }
    }

    private inner class SignalListener(private val pc: PcInfo) : WebSocketListener() {
        override fun onOpen(webSocket: WebSocket, response: Response) {
            send(JSONObject().put("type", "hello").put("name", "Quest/${Build.MODEL}"))
            send(JSONObject().put("type", "connect"))
        }

        override fun onMessage(webSocket: WebSocket, text: String) {
            handleSignal(text)
        }

        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
            post { statusText.text = "Connection failed: ${t.message}" }
        }

        override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
            post { statusText.text = "Disconnected" }
        }
    }

    private fun handleSignal(text: String) {
        val msg = try {
            JSONObject(text)
        } catch (_: Exception) {
            return
        }
        when (msg.optString("type")) {
            "welcome", "streams" -> {
                val arr: JSONArray? = msg.optJSONArray("streams")
                pendingStreamCount = maxOf(1, arr?.length() ?: 1)
                // if a peer is already up, no renegotiation needed for v0.1
            }
            "offer" -> post { startPeer(msg.optString("sdp")) }
            "ice" -> {
                val c = msg.optJSONObject("candidate") ?: return
                val candidateStr = c.optString("candidate")
                if (candidateStr.isNotEmpty()) {
                    val cand = IceCandidate(
                        c.optString("sdpMid"),
                        c.optInt("sdpMLineIndex", 0),
                        candidateStr,
                    )
                    runCatching { peer?.addIceCandidate(cand) }
                }
            }
        }
    }

    // ---------- WebRTC ----------

    private fun initFactory() {
        PeerConnectionFactory.initialize(
            PeerConnectionFactory.InitializationOptions.builder(applicationContext)
                .setEnableInternalTracer(false)
                .createInitializationOptions()
        )
        val egl = eglBase ?: return
        factory = PeerConnectionFactory.builder()
            .setVideoDecoderFactory(DefaultVideoDecoderFactory(egl.eglBaseContext))
            .setVideoEncoderFactory(DefaultVideoEncoderFactory(egl.eglBaseContext, true, true))
            .createPeerConnectionFactory()
    }

    private fun startPeer(offerSdp: String) {
        closePeer()
        val f = factory ?: return
        val config = PeerConnection.RTCConfiguration(ArrayList())
        config.sdpSemantics = PeerConnection.SdpSemantics.UNIFIED_PLAN
        peer = f.createPeerConnection(config, PeerObserver())
            ?: run {
                statusText.text = "Failed to create peer connection"
                return
            }

        // recvonly transceiver per expected monitor stream
        repeat(pendingStreamCount) {
            peer?.addTransceiver(
                MediaStreamTrack.MediaType.MEDIA_TYPE_VIDEO,
                RtpTransceiver.RtpTransceiverInit(RtpTransceiver.RtpTransceiverDirection.RECV_ONLY),
            )
        }

        peer?.setRemoteDescription(
            object : SdpObserver {
                override fun onCreateSuccess(desc: SessionDescription?) {}
                override fun onSetSuccess() { post { createAnswer() } }
                override fun onCreateFailure(error: String?) { post { statusText.text = "offer error: $error" } }
                override fun onSetFailure(error: String?) { post { statusText.text = "offer set error: $error" } }
            },
            SessionDescription(SessionDescription.Type.OFFER, offerSdp),
        )
        statusText.text = "Negotiating…"
    }

    private fun createAnswer() {
        val p = peer ?: return
        p.createAnswer(
            object : SdpObserver {
                override fun onCreateSuccess(desc: SessionDescription) {
                    p.setLocalDescription(
                        object : SdpObserver {
                            override fun onCreateSuccess(desc: SessionDescription?) {}
                            override fun onSetSuccess() {
                                send(JSONObject().put("type", "answer").put("sdp", desc.description))
                            }
                            override fun onCreateFailure(error: String?) {}
                            override fun onSetFailure(error: String?) {
                                post { statusText.text = "local desc error: $error" }
                            }
                        },
                        desc,
                    )
                }
                override fun onSetSuccess() {}
                override fun onCreateFailure(error: String?) {
                    post { statusText.text = "answer error: $error" }
                }
                override fun onSetFailure(error: String?) {}
            },
            MediaConstraints(),
        )
    }

    private inner class PeerObserver : PeerConnection.Observer {
        override fun onIceCandidate(candidate: IceCandidate?) {
            if (candidate != null) {
                send(
                    JSONObject().put("type", "ice").put(
                        "candidate",
                        JSONObject()
                            .put("candidate", candidate.sdp)
                            .put("sdpMid", candidate.sdpMid)
                            .put("sdpMLineIndex", candidate.sdpMLineIndex),
                    )
                )
            }
        }

        override fun onIceConnectionChange(state: PeerConnection.IceConnectionState?) {
            if (state == PeerConnection.IceConnectionState.CONNECTED) {
                post { statusText.text = "Connected — video streaming" }
            } else if (state == PeerConnection.IceConnectionState.FAILED) {
                post { statusText.text = "Connection failed (ICE)" }
            }
        }

        override fun onTrack(transceiver: RtpTransceiver?) {
            val track = transceiver?.receiver?.track() as? VideoTrack ?: return
            post { addTrack(track) }
        }

        override fun onAddStream(stream: MediaStream?) {
            stream?.videoTracks?.firstOrNull()?.let { post { addTrack(it) } }
        }

        override fun onIceCandidatesRemoved(candidates: Array<out IceCandidate>?) {}
        override fun onSignalingChange(state: PeerConnection.SignalingState?) {}
        override fun onIceConnectionReceivingChange(receiving: Boolean) {}
        override fun onIceGatheringChange(state: PeerConnection.IceGatheringState?) {}
        override fun onRemoveStream(stream: MediaStream?) {}
        override fun onDataChannel(dc: DataChannel?) {}
        override fun onRenegotiationNeeded() {}
    }

    private fun addTrack(track: VideoTrack) {
        if (tracks.contains(track)) return
        tracks.add(track)
        val button = Button(this@MainActivity)
        button.text = "Monitor ${tracks.size}"
        button.setOnClickListener { selectTrack(tracks.indexOf(track)) }
        streamBar.addView(
            button,
            LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ),
        )
        if (tracks.size == 1) selectTrack(0)
    }

    private fun selectTrack(index: Int) {
        if (index < 0 || index >= tracks.size) return
        currentTrack?.let { runCatching { it.removeSink(render) } }
        currentTrack = tracks[index]
        currentTrack?.addSink(render)
        Toast.makeText(this, "Showing monitor ${index + 1}", Toast.LENGTH_SHORT).show()
    }

    private fun closePeer() {
        currentTrack?.let { runCatching { it.removeSink(render) } }
        currentTrack = null
        runCatching { peer?.close() }
        peer = null
    }
}
