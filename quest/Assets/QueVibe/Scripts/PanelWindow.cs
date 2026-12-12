using TMPro;
using UnityEngine;
using Unity.WebRTC;
using UnityEngine.XR.Interaction.Toolkit;

namespace QueVibe
{
    /// <summary>
    /// One floating "window" in VR — renders a single video track (one PC monitor).
    /// Can be grabbed and dragged (XRGrabInteractable), closed via Close().
    /// </summary>
    [RequireComponent(typeof(BoxCollider))]
    public class PanelWindow : MonoBehaviour
    {
        [Header("Panel size (meters)")]
        public float panelWidth = 1.6f;

        private VideoStreamTrack track;
        private StreamInfo info;
        private RenderTexture renderTexture;
        private Material material;
        private TextMeshPro titleText;
        private XRGrabInteractable grab;

        public StreamInfo Info => info;

        /// <summary>Create a panel for the given video track.</summary>
        public void Setup(VideoStreamTrack videoTrack, StreamInfo streamInfo, string title)
        {
            track = videoTrack;
            info = streamInfo;

            float aspect = streamInfo != null && streamInfo.Height > 0
                ? (float)streamInfo.Width / streamInfo.Height
                : 16f / 9f;
            float h = panelWidth / aspect;
            transform.localScale = new Vector3(panelWidth, h, 0.02f);

            // backing quad (own object so it textures cleanly)
            var quad = GameObject.CreatePrimitive(PrimitiveType.Quad);
            quad.transform.SetParent(transform, false);
            quad.transform.localPosition = Vector3.zero;
            quad.transform.localRotation = Quaternion.identity;
            quad.transform.localScale = Vector3.one;
            var collider = quad.GetComponent<Collider>();
            if (collider) Destroy(collider);

            renderTexture = new RenderTexture(
                streamInfo?.Width ?? 1920, streamInfo?.Height ?? 1080, 0, RenderTextureFormat.BGRA32);
            renderTexture.Create();

            material = new Material(Shader.Find("Unlit/Texture"));
            material.mainTexture = renderTexture;
            quad.GetComponent<MeshRenderer>().material = material;

            // title (monitor name)
            var titleObj = new GameObject("Title");
            titleObj.transform.SetParent(transform, false);
            titleObj.transform.localPosition = new Vector3(0, 0.55f, -0.02f);
            titleObj.transform.localRotation = Quaternion.identity;
            titleText = titleObj.AddComponent<TextMeshPro>();
            titleText.text = title;
            titleText.fontSize = 0.08f;
            titleText.alignment = TextAlignmentOptions.Center;
            titleText.color = Color.white;

            // draggable via XR Interaction Toolkit
            var box = GetComponent<BoxCollider>();
            box.size = new Vector3(1, 1, 0.05f);
            box.center = Vector3.zero;
            grab = gameObject.AddComponent<XRGrabInteractable>();
            grab.movementType = XRBaseInteractable.MovementType.Kinematic;
        }

        private void Update()
        {
            MainThreadDispatcher.Update();
            // VideoStreamTrack.Texture updates with every received frame
            if (track != null && track.Texture != null && renderTexture != null)
            {
                Graphics.CopyTexture(track.Texture, renderTexture);
            }
        }

        public void Close()
        {
            if (renderTexture != null) renderTexture.Release();
            Destroy(gameObject);
        }

        private void OnDestroy()
        {
            if (renderTexture != null) renderTexture.Release();
        }
    }
}
