Shader "FogVoyage/GlazedHarbor" {
 Properties {
  _MainTex ("Grain",2D) = "white" {}
  _Color ("Enamel",Color) = (1,1,1,1)
  _Relief ("Normal RGB",2D) = "gray" {}
  _Metal ("Metal mask",2D) = "white" {}
  _Glow ("Glow",Float) = 0
 }
 SubShader { Tags { "RenderType"="Opaque" } Pass {
 CGPROGRAM
 #pragma vertex vert
 #pragma fragment frag
 #include "UnityCG.cginc"
 sampler2D _MainTex, _Relief, _Metal;
 float4 _Color; float _Glow;
 struct OutV { float4 pos:SV_POSITION; float2 uv:TEXCOORD0; float3 n:TEXCOORD1; float3 t:TEXCOORD2; float3 b:TEXCOORD3; float3 view:TEXCOORD4; };
 OutV vert(appdata_full v) {
   OutV o; o.pos=UnityObjectToClipPos(v.vertex); o.uv=v.texcoord.xy;
   o.n=UnityObjectToWorldNormal(v.normal); o.t=UnityObjectToWorldDir(v.tangent.xyz);
   o.b=cross(o.n,o.t)*v.tangent.w*unity_WorldTransformParams.w;
   o.view=WorldSpaceViewDir(v.vertex); return o;
 }
 float4 frag(OutV v):SV_Target {
   float2 d=tex2D(_Relief,v.uv).rg*2-1;
   float3 n=normalize(v.n+v.t*d.x+v.b*d.y);
   float3 l=normalize(float3(-.45,.8,-.36));
   float3 col=tex2D(_MainTex,v.uv).rgb*_Color.rgb;
   float shine=pow(saturate(dot(n,normalize(normalize(v.view)+l))),18)*tex2D(_Metal,v.uv).r;
   return float4(col*(.51+.49*saturate(dot(n,l))+_Glow)+float3(.32,.28,.16)*shine,1);
 }
 ENDCG
 } } }