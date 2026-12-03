import{r as l,T as B,u as I,j as o}from"./index-BuS6Uka9.js";const L=({isOpen:C,onClose:b})=>{const[k,x]=l.useState(!1),[i,p]=l.useState(""),[v,c]=l.useState(null),[f,s]=l.useState(""),t=l.useContext(B).isDarkMode,{currentProjectId:n,currentProjectName:X,projectList:g,createNewProject:w,saveCurrentProject:j,loadProject:u,deleteProject:z,renameProject:S,duplicateProject:R,exportProject:T}=I();if(!C)return null;const m=()=>{if(i.trim()){w(i.trim()),p(""),x(!1);const e=document.createElement("div");e.textContent=`✨ 新项目"${i.trim()}"已创建`,e.style.cssText=`
        position: fixed;
        top: 80px;
        left: 50%;
        transform: translateX(-50%);
        background: rgba(34,197,94,0.9);
        color: white;
        padding: 12px 20px;
        border-radius: 8px;
        font-size: 14px;
        z-index: 9999;
        box-shadow: 0 4px 12px rgba(0,0,0,0.15);
        backdrop-filter: blur(10px);
      `,document.body.appendChild(e),setTimeout(()=>document.body.removeChild(e),3e3)}},h=(e,d)=>{var r;if(d.trim()&&d.trim()!==((r=g.find(a=>a.id===e))==null?void 0:r.name)){S(e,d.trim()),c(null),s("");const a=document.createElement("div");a.textContent=`✏️ 项目已重命名为"${d.trim()}"`,a.style.cssText=`
        position: fixed;
        top: 80px;
        left: 50%;
        transform: translateX(-50%);
        background: rgba(59,130,246,0.9);
        color: white;
        padding: 12px 20px;
        border-radius: 8px;
        font-size: 14px;
        z-index: 9999;
        box-shadow: 0 4px 12px rgba(0,0,0,0.15);
        backdrop-filter: blur(10px);
      `,document.body.appendChild(a),setTimeout(()=>document.body.removeChild(a),3e3)}else c(null),s("")},P=(e,d)=>{if(confirm(`确定要删除项目"${d}"吗？

这个操作不可撤销，所有项目数据将被永久删除。`)){z(e);const r=document.createElement("div");r.textContent=`🗑️ 项目"${d}"已删除`,r.style.cssText=`
        position: fixed;
        top: 80px;
        left: 50%;
        transform: translateX(-50%);
        background: rgba(239,68,68,0.9);
        color: white;
        padding: 12px 20px;
        border-radius: 8px;
        font-size: 14px;
        z-index: 9999;
        box-shadow: 0 4px 12px rgba(0,0,0,0.15);
        backdrop-filter: blur(10px);
      `,document.body.appendChild(r),setTimeout(()=>document.body.removeChild(r),3e3)}},E=(e,d)=>{R(e);const r=document.createElement("div");r.textContent=`�� 项目"${d}"已复制`,r.style.cssText=`
      position: fixed;
      top: 80px;
      left: 50%;
      transform: translateX(-50%);
      background: rgba(139,69,19,0.9);
      color: white;
      padding: 12px 20px;
      border-radius: 8px;
      font-size: 14px;
      z-index: 9999;
      box-shadow: 0 4px 12px rgba(0,0,0,0.15);
      backdrop-filter: blur(10px);
    `,document.body.appendChild(r),setTimeout(()=>document.body.removeChild(r),3e3)},D=(e,d)=>{T(e);const r=document.createElement("div");r.textContent=`📤 项目"${d}"已导出`,r.style.cssText=`
      position: fixed;
      top: 80px;
      left: 50%;
      transform: translateX(-50%);
      background: rgba(168,85,247,0.9);
      color: white;
      padding: 12px 20px;
      border-radius: 8px;
      font-size: 14px;
      z-index: 9999;
      box-shadow: 0 4px 12px rgba(0,0,0,0.15);
      backdrop-filter: blur(10px);
    `,document.body.appendChild(r),setTimeout(()=>document.body.removeChild(r),3e3)},W=(e,d)=>{if(n&&n!==e){if(confirm(`确定要切换到项目"${d}"吗？

当前项目的修改将被自动保存。`)){u(e),b();const r=document.createElement("div");r.textContent=`📂 已切换到项目"${d}"`,r.style.cssText=`
          position: fixed;
          top: 80px;
          left: 50%;
          transform: translateX(-50%);
          background: rgba(34,197,94,0.9);
          color: white;
          padding: 12px 20px;
          border-radius: 8px;
          font-size: 14px;
          z-index: 9999;
          box-shadow: 0 4px 12px rgba(0,0,0,0.15);
          backdrop-filter: blur(10px);
        `,document.body.appendChild(r),setTimeout(()=>document.body.removeChild(r),3e3)}}else u(e),b()},y=[...g].sort((e,d)=>new Date(d.updatedAt).getTime()-new Date(e.updatedAt).getTime());return o.jsxs("div",{style:{position:"fixed",top:0,left:0,right:0,bottom:0,backgroundColor:"rgba(0,0,0,0.5)",display:"flex",alignItems:"center",justifyContent:"center",zIndex:1e3,backdropFilter:"blur(4px)"},children:[o.jsxs("div",{style:{width:"90%",maxWidth:800,height:"80%",maxHeight:600,backgroundColor:t?"#1f2937":"#ffffff",borderRadius:16,boxShadow:"0 20px 60px rgba(0,0,0,0.3)",display:"flex",flexDirection:"column",overflow:"hidden"},children:[o.jsxs("div",{style:{padding:"20px 24px",borderBottom:t?"1px solid rgba(75,85,99,0.3)":"1px solid rgba(229,231,235,0.8)",display:"flex",alignItems:"center",justifyContent:"space-between"},children:[o.jsxs("div",{children:[o.jsx("h2",{style:{margin:0,fontSize:"20px",fontWeight:600,color:t?"#f9fafb":"#111827"},children:"📁 项目管理"}),o.jsx("div",{style:{fontSize:"14px",color:t?"#9ca3af":"#6b7280",marginTop:4},children:"管理您的白板项目，支持创建、保存、加载和导出"})]}),o.jsx("button",{onClick:b,style:{padding:"8px",border:"none",borderRadius:8,backgroundColor:t?"rgba(75,85,99,0.3)":"rgba(243,244,246,0.8)",color:t?"#d1d5db":"#374151",cursor:"pointer",fontSize:"18px",width:36,height:36,display:"flex",alignItems:"center",justifyContent:"center"},children:"×"})]}),o.jsxs("div",{style:{padding:"16px 24px",borderBottom:t?"1px solid rgba(75,85,99,0.2)":"1px solid rgba(229,231,235,0.6)",display:"flex",gap:12},children:[o.jsx("button",{onClick:()=>x(!0),style:{padding:"8px 16px",border:"none",borderRadius:8,backgroundColor:t?"rgba(59,130,246,0.2)":"rgba(59,130,246,0.1)",color:t?"#60a5fa":"#3b82f6",cursor:"pointer",fontSize:"14px",fontWeight:500,display:"flex",alignItems:"center",gap:6},children:"✨ 新建项目"}),o.jsx("button",{onClick:()=>{j();const e=document.createElement("div");e.textContent="💾 当前项目已保存",e.style.cssText=`
                position: fixed;
                top: 80px;
                left: 50%;
                transform: translateX(-50%);
                background: rgba(34,197,94,0.9);
                color: white;
                padding: 12px 20px;
                border-radius: 8px;
                font-size: 14px;
                z-index: 9999;
                box-shadow: 0 4px 12px rgba(0,0,0,0.15);
                backdrop-filter: blur(10px);
              `,document.body.appendChild(e),setTimeout(()=>document.body.removeChild(e),3e3)},disabled:!n,style:{padding:"8px 16px",border:"none",borderRadius:8,backgroundColor:n?t?"rgba(34,197,94,0.2)":"rgba(34,197,94,0.1)":t?"rgba(75,85,99,0.2)":"rgba(243,244,246,0.5)",color:n?t?"#4ade80":"#16a34a":t?"#6b7280":"#9ca3af",cursor:n?"pointer":"not-allowed",fontSize:"14px",fontWeight:500,display:"flex",alignItems:"center",gap:6},children:"💾 保存当前"})]}),o.jsx("div",{style:{flex:1,overflow:"auto",padding:"20px 24px"},children:y.length===0?o.jsxs("div",{style:{textAlign:"center",padding:"60px 20px",color:t?"#9ca3af":"#6b7280"},children:[o.jsx("div",{style:{fontSize:"48px",marginBottom:16},children:"📝"}),o.jsx("div",{style:{fontSize:"18px",marginBottom:8},children:"还没有项目"}),o.jsx("div",{style:{fontSize:"14px"},children:'点击"新建项目"创建您的第一个白板项目'})]}):o.jsx("div",{style:{display:"grid",gridTemplateColumns:"repeat(auto-fill, minmax(300px, 1fr))",gap:16},children:y.map(e=>o.jsxs("div",{style:{padding:16,borderRadius:12,backgroundColor:t?"rgba(55,65,81,0.5)":"rgba(249,250,251,0.8)",border:n===e.id?t?"2px solid #3b82f6":"2px solid #2563eb":t?"1px solid rgba(75,85,99,0.3)":"1px solid rgba(229,231,235,0.8)",position:"relative"},children:[n===e.id&&o.jsx("div",{style:{position:"absolute",top:8,right:8,padding:"2px 8px",borderRadius:12,backgroundColor:t?"#3b82f6":"#2563eb",color:"white",fontSize:"10px",fontWeight:500},children:"当前"}),v===e.id?o.jsx("input",{type:"text",value:f,onChange:d=>s(d.target.value),onBlur:()=>h(e.id,f),onKeyDown:d=>{d.key==="Enter"?h(e.id,f):d.key==="Escape"&&(c(null),s(""))},autoFocus:!0,style:{width:"100%",padding:"4px 8px",border:t?"1px solid #4b5563":"1px solid #d1d5db",borderRadius:4,backgroundColor:t?"#374151":"#ffffff",color:t?"#f9fafb":"#111827",fontSize:"16px",fontWeight:600}}):o.jsx("h3",{style:{margin:"0 0 8px 0",fontSize:"16px",fontWeight:600,color:t?"#f9fafb":"#111827",cursor:"pointer",paddingRight:n===e.id?60:0},onClick:()=>{c(e.id),s(e.name)},title:"点击重命名",children:e.name}),o.jsxs("div",{style:{fontSize:"12px",color:t?"#9ca3af":"#6b7280",marginBottom:12},children:[o.jsxs("div",{children:["创建：",new Date(e.createdAt).toLocaleString()]}),o.jsxs("div",{children:["更新：",new Date(e.updatedAt).toLocaleString()]})]}),o.jsxs("div",{style:{display:"flex",gap:8,flexWrap:"wrap"},children:[o.jsx("button",{onClick:()=>W(e.id,e.name),style:{padding:"6px 12px",border:"none",borderRadius:6,backgroundColor:t?"rgba(34,197,94,0.2)":"rgba(34,197,94,0.1)",color:t?"#4ade80":"#16a34a",cursor:"pointer",fontSize:"12px",fontWeight:500},children:"📂 打开"}),o.jsx("button",{onClick:()=>E(e.id,e.name),style:{padding:"6px 12px",border:"none",borderRadius:6,backgroundColor:t?"rgba(139,69,19,0.2)":"rgba(139,69,19,0.1)",color:t?"#d97706":"#92400e",cursor:"pointer",fontSize:"12px",fontWeight:500},children:"📋 复制"}),o.jsx("button",{onClick:()=>D(e.id,e.name),style:{padding:"6px 12px",border:"none",borderRadius:6,backgroundColor:t?"rgba(168,85,247,0.2)":"rgba(168,85,247,0.1)",color:t?"#a855f7":"#7c3aed",cursor:"pointer",fontSize:"12px",fontWeight:500},children:"📤 导出"}),o.jsx("button",{onClick:()=>P(e.id,e.name),style:{padding:"6px 12px",border:"none",borderRadius:6,backgroundColor:t?"rgba(239,68,68,0.2)":"rgba(239,68,68,0.1)",color:t?"#f87171":"#dc2626",cursor:"pointer",fontSize:"12px",fontWeight:500},children:"🗑️ 删除"})]})]},e.id))})})]}),k&&o.jsx("div",{style:{position:"absolute",top:0,left:0,right:0,bottom:0,backgroundColor:"rgba(0,0,0,0.5)",display:"flex",alignItems:"center",justifyContent:"center",zIndex:1010},children:o.jsxs("div",{style:{width:400,backgroundColor:t?"#1f2937":"#ffffff",borderRadius:12,padding:24,boxShadow:"0 20px 60px rgba(0,0,0,0.3)"},children:[o.jsx("h3",{style:{margin:"0 0 16px 0",fontSize:"18px",color:t?"#f9fafb":"#111827"},children:"✨ 新建项目"}),o.jsx("input",{type:"text",value:i,onChange:e=>p(e.target.value),placeholder:"请输入项目名称",onKeyDown:e=>{e.key==="Enter"?m():e.key==="Escape"&&(x(!1),p(""))},autoFocus:!0,style:{width:"100%",padding:"12px 16px",border:t?"1px solid #4b5563":"1px solid #d1d5db",borderRadius:8,backgroundColor:t?"#374151":"#ffffff",color:t?"#f9fafb":"#111827",fontSize:"14px",marginBottom:20,boxSizing:"border-box"}}),o.jsxs("div",{style:{display:"flex",gap:8,justifyContent:"flex-end"},children:[o.jsx("button",{onClick:()=>{x(!1),p("")},style:{padding:"8px 16px",border:"none",borderRadius:6,backgroundColor:t?"rgba(75,85,99,0.3)":"rgba(243,244,246,0.8)",color:t?"#d1d5db":"#374151",cursor:"pointer",fontSize:"14px"},children:"取消"}),o.jsx("button",{onClick:m,disabled:!i.trim(),style:{padding:"8px 16px",border:"none",borderRadius:6,backgroundColor:i.trim()?t?"#3b82f6":"#2563eb":t?"rgba(75,85,99,0.3)":"rgba(243,244,246,0.8)",color:i.trim()?"white":t?"#6b7280":"#9ca3af",cursor:i.trim()?"pointer":"not-allowed",fontSize:"14px",fontWeight:500},children:"创建"})]})]})})]})};export{L as default};
