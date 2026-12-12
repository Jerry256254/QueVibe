package com.quevibe.quest

import android.app.Activity
import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.View
import android.view.ViewGroup
import android.widget.BaseAdapter
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ListView
import android.widget.TextView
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
class PcInfo(
    val name: String,
    val lanIp: String,
    val tsIp: String,      // empty when the PC does not publish Tailscale
    val port: Int,
    val monitors: Int,
) {
    val key: String get() = name + lanIp + tsIp + port
}

/**
 * QueVibe Quest client (Midnight theme): discovers PCs via mDNS, connects
 * over WebSocket signaling, renders shared monitors as WebRTC video.
 * On Horizon OS it opens as a windowed 2D app.
 */
class MainActivity : Activity() {

    companion object {
        private const val SERVICE_TYPE = "_quevibe._tcp"
        private const val COLOR_PAPER = 0xFF14100C.toInt()
        private const val COLOR_ACCENT = 0xFFF5B54A.toInt()
        private const val COLOR_DANGER = 0xFFE0684B.toInt()
    }

    private val main = Handler(Looper.getMainLooper())

    private lateinit var statusDot: View
    private lateinit var statusText: TextView
    private lateinit var pcList: ListView
    private lateinit var emptyState: View
    private lateinit var streamBar: LinearLayout
    private lateinit var render: SurfaceViewRenderer

    private var nsd: NsdManager? = null
    private val pcs = ConcurrentHashMap<String, PcInfo>()
    private var pcsList: List<PcInfo> = emptyList()

    private val http: OkHttpClient by lazy {
        OkHttpClient.Builder().pingInterval(20, TimeUnit.SECONDS).build()
    }
    private var ws: WebSocket? = null

    // WebRTC state
    private var eglBase: EglBase? = null
    private var factory: PeerConnectionFactory? = null
    private var peer: PeerConnection? = null
    private var pendingStreamCount = 1
    private var sessionUp = false
    private val tracks = mutableListOf<VideoTrack>()
    private var currentTrack: VideoTrack? = null

    // ---------- lifecycle ----------

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        statusDot = findViewById(R.id.statusDot)
        statusText = findViewById(R.id.status)
        pcList = findViewById(R.id.pcList)
        emptyState = findViewById(R.id.emptyState)
        streamBar = findViewById(R.id.streamBar)
        render = findViewById(R.id.render)

        pcList.adapter = PcAdapter()
        pcList.setOnItemClickListener { _, _, position, _ ->
            if (position < pcsList.size) connectTo(pcsList[position])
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

    // ---------- PC list (cards) ----------

    private inner class PcAdapter : BaseAdapter() {
        override fun getCount() = pcsList.size
        override fun getItem(position: Int) = pcsList[position]
        override fun getItemId(position: Int) = position.toLong()
        override fun getView(position: Int, convertView: View?, parent: ViewGroup): View {
            val v = convertView
                ?: layoutInflater.inflate(R.layout.list_item_pc, parent, false)
            val pc = pcsList[position]
            v.findViewById<TextView>(R.id.pcName).text = pc.name
            val hostLine = if (pc.tsIp.isNotEmpty()) "${pc.lanIp}:${pc.port} · ts" else "${pc.lanIp}:${pc.port}"
            v.findViewById<TextView>(R.id.pcHost).text = hostLine
            v.findViewById<TextView>(R.id.pcMon).text =
                if (pc.monitors == 1) "1 monitor" else "${pc.monitors} monitors"
            return v
        }
    }

    private fun setState(text: String, dotColor: Int = COLOR_ACCENT) {
        statusText.text = text
        statusDot.background?.setTint(dotColor)
    }

    private fun refreshList() {
        pcsList = pcs.values.sortedBy { it.name.lowercase() }
        (pcList.adapter as BaseAdapter).notifyDataSetChanged()
        pcList.visibility = if (pcsList.isEmpty()) View.GONE else View.VISIBLE
        emptyState.visibility = if (pcsList.isEmpty()) View.VISIBLE else View.GONE
        if (pcsList.isEmpty()) {
            setState("Scanning for PCs… ($SERVICE_TYPE)")
        } else {
            setState(
                if (pcsList.size == 1) "1 PC found — tap to connect"
                else "${pcsList.size} PCs found — tap to connect"
            )
        }
    }

    // ---------- discovery (mDNS) ----------

    private fun startDiscovery() {
        setState("Scanning for PCs… ($SERVICE_TYPE)")
        try {
            nsd?.discoverServices(SERVICE_TYPE, NsdManager.PROTOCOL_DNS_SD, discoveryListener)
        } catch (e: Exception) {
            setState("mDNS failed: ${e.message}", COLOR_DANGER)
        }
    }

    private fun stopDiscovery() {
        runCatching { nsd?.stopServiceDiscovery(discoveryListener) }
    }

    private val discoveryListener = object : NsdManager.DiscoveryListener {
        override fun onDiscoveryStarted(serviceType: String?) {}
        override fun onStartDiscoveryFailed(serviceType: String?, errorCode: Int) {
            post { setState("mDNS start failed ($errorCode)", COLOR_DANGER) }
        }
        override fun onServiceFound(serviceInfo: NsdServiceInfo?) {
            runCatching { nsd?.resolveService(serviceInfo, resolveListener) }
        }
        override fun onServiceLost(serviceInfo: NsdServiceInfo?) {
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
            val ts = attr("ts_ip") ?: ""
            val monitors = attr("monitors")?.toIntOrNull() ?: 1
            val pc = PcInfo(name, lan, ts, info.port, monitors)
            pcs[pc.key] = pc
            post { refreshList() }
        }
    }

    // ---------- signaling (WebSocket) ----------

    /** Connection candidates, LAN first — Tailscale only as a fallback. */
    private fun candidates(pc: PcInfo): List<String> =
        linkedSetOf(pc.lanIp, pc.tsIp).filter { it.isNotEmpty() }.toList()

    private fun connectTo(pc: PcInfo) {
        closePeer()
        tracks.clear()
        streamBar.removeAllViews()
        tryConnect(pc, candidates(pc), 0)
    }

    private fun tryConnect(pc: PcInfo, hosts: List<String>, index: Int) {
        if (index >= hosts.size) {
            setState(
                "Connection failed — ${pc.name} unreachable on LAN and Tailscale",
                COLOR_DANGER,
            )
            return
        }
        val host = hosts[index]
        setState("Connecting to ${pc.name} ($host:${pc.port})…")
        val url = "ws://$host:${pc.port}/ws"
        ws = http.newWebSocket(
            Request.Builder().url(url).build(),
            SignalListener(pc, hosts, index),
        )
    }

    private fun send(payload: JSONObject) {
        try {
            ws?.send(payload.toString())
        } catch (_: Exception) {
        }
    }

    private inner class SignalListener(
        private val pc: PcInfo,
        private val hosts: List<String>,
        private val index: Int,
    ) : WebSocketListener() {
        override fun onOpen(webSocket: WebSocket, response: Response) {
            send(JSONObject().put("type", "hello").put("name", "Quest/${Build.MODEL}"))
            send(JSONObject().put("type", "connect"))
        }

        override fun onMessage(webSocket: WebSocket, text: String) {
            handleSignal(text)
        }

        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
            post {
                if (sessionUp) {
                    setState("Disconnected: ${t.message}", COLOR_DANGER)
                } else {
                    // try the next candidate (e.g. LAN failed -> Tailscale)
                    tryConnect(pc, hosts, index + 1)
                }
            }
        }

        override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
            post { setState("Disconnected") }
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
            }
            "offer" -> {
                sessionUp = true
                post { startPeer(msg.optString("sdp")) }
            }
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
                setState("Failed to create peer connection", COLOR_DANGER)
                return
            }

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
                override fun onCreateFailure(error: String?) {
                    post { setState("Offer error: $error", COLOR_DANGER) }
                }
                override fun onSetFailure(error: String?) {
                    post { setState("Offer set error: $error", COLOR_DANGER) }
                }
            },
            SessionDescription(SessionDescription.Type.OFFER, offerSdp),
        )
        setState("Negotiating…")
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
                                post { setState("Local description error: $error", COLOR_DANGER) }
                            }
                        },
                        desc,
                    )
                }
                override fun onSetSuccess() {}
                override fun onCreateFailure(error: String?) {
                    post { setState("Answer error: $error", COLOR_DANGER) }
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
            when (state) {
                PeerConnection.IceConnectionState.CONNECTED ->
                    post { setState("Connected — streaming", COLOR_ACCENT) }
                PeerConnection.IceConnectionState.FAILED ->
                    post { setState("Connection failed (ICE)", COLOR_DANGER) }
                else -> {}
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
        val dp = { v: Int -> (v * resources.displayMetrics.density).toInt() }

        val button = Button(this@MainActivity)
        button.text = "Monitor ${tracks.size}"
        button.isAllCaps = false
        button.background = getDrawable(R.drawable.bg_chip)
        button.setTextColor(getColorStateList(R.color.chip_text))
        button.setPadding(dp(16), dp(6), dp(16), dp(6))
        button.textSize = 13f
        button.setOnClickListener { selectTrack(tracks.indexOf(track)) }
        val lp = LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT,
            ViewGroup.LayoutParams.WRAP_CONTENT,
        )
        lp.marginEnd = dp(10)
        streamBar.addView(button, lp)

        if (tracks.size == 1) selectTrack(0)
    }

    private fun selectTrack(index: Int) {
        if (index < 0 || index >= tracks.size) return
        currentTrack?.let { runCatching { it.removeSink(render) } }
        currentTrack = tracks[index]
        currentTrack?.addSink(render)
        for (i in 0 until streamBar.childCount) {
            streamBar.getChildAt(i).isSelected = (i == index)
        }
    }

    private fun closePeer() {
        sessionUp = false
        currentTrack?.let { runCatching { it.removeSink(render) } }
        currentTrack = null
        runCatching { peer?.close() }
        peer = null
    }
}
