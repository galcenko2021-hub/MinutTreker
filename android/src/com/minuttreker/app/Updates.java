package com.minuttreker.app;

import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import java.io.*;
import java.net.*;
import java.security.MessageDigest;
import java.util.*;
import org.json.*;

/** Публичные релизы: никакие токены GitHub/Telegram в приложении не нужны. */
final class Updates {
    static final String API="https://api.github.com/repos/galcenko2021-hub/MinutTreker";
    final Context ctx;
    final String current;
    volatile String state="idle", message="", latest="";
    volatile int percent;
    volatile boolean ready;
    Updates(Context c) {
        ctx=c;
        try { current=c.getPackageManager().getPackageInfo(c.getPackageName(),0).versionName; }
        catch(Exception e) { throw new IllegalStateException(e); }
    }
    static long version(String tag) {
        if (!tag.matches("v?[0-9]{1,5}\\.[0-9]{1,5}(\\.[0-9]{1,5})?")) return 0;
        String[] parts=tag.replaceFirst("^v", "").split("\\.");
        return Long.parseLong(parts[0])*10000000000L+Long.parseLong(parts[1])*100000L+(parts.length>2?Long.parseLong(parts[2]):0);
    }
    Map<String,Object> snapshot() {
        Map<String,Object> m=new LinkedHashMap<>();
        m.put("current",current); m.put("latest",latest); m.put("state",state); m.put("message",message);
        m.put("percent",percent); m.put("ready",ready); return m;
    }
    synchronized boolean start() {
        if (state.equals("checking")||state.equals("downloading")) return false;
        state="checking"; message="Проверяю релизы…"; percent=0; ready=false;
        new Thread(this::run,"app-update").start(); return true;
    }
    static HttpURLConnection connect(String url,String accept) throws Exception {
        HttpURLConnection c=(HttpURLConnection)new URL(url).openConnection();
        c.setConnectTimeout(15000); c.setReadTimeout(30000); c.setInstanceFollowRedirects(false);
        c.setRequestProperty("Accept",accept); c.setRequestProperty("User-Agent","MinutTreker"); return c;
    }
    File file() { return new File(ctx.getCacheDir(),"updates/MinutTreker.apk"); }
    void run() {
        File part=new File(ctx.getCacheDir(),"updates/update.part");
        try {
            HttpURLConnection c=connect(API+"/releases?per_page=100","application/vnd.github+json");
            JSONArray releases;
            try {
                if(c.getResponseCode()!=200) throw new IOException("GitHub response");
                try(InputStream in=c.getInputStream(); ByteArrayOutputStream out=new ByteArrayOutputStream()) {
                    byte[] buf=new byte[8192]; int n;
                    while((n=in.read(buf))!=-1) { if(out.size()+n>8*1024*1024) throw new IOException("metadata too large"); out.write(buf,0,n); }
                    releases=new JSONArray(new String(out.toByteArray(),"UTF-8"));
                }
            } finally { c.disconnect(); }
            JSONObject chosen=null; long best=version(current);
            for(int i=0;i<releases.length();i++) {
                JSONObject r=releases.getJSONObject(i);
                long v=version(r.optString("tag_name"));
                if(r.optBoolean("draft")||v<=best) continue;
                JSONArray assets=r.getJSONArray("assets");
                for(int j=0;j<assets.length();j++) {
                    JSONObject a=assets.getJSONObject(j);
                    if(a.optString("name").equals("MinutTreker-Android.apk")&&a.optString("state").equals("uploaded")) {
                        chosen=a; best=v; latest=r.getString("tag_name").replaceFirst("^v","");
                    }
                }
            }
            if(chosen==null) { state="current"; message="Установлена последняя доступная версия."; return; }
            String digest=chosen.optString("digest"); long size=chosen.getLong("size"), id=chosen.getLong("id");
            if(!digest.matches("sha256:[0-9a-fA-F]{64}")||size<=0||size>250*1024*1024L||id<=0) throw new IOException("invalid asset");
            state="downloading"; message="Новая версия найдена. Скачиваю…";
            file().getParentFile().mkdirs();
            c=connect(API+"/releases/assets/"+id,"application/octet-stream");
            try {
                int status=c.getResponseCode();
                if(status==302||status==301||status==307) {
                    URL u=new URL(c.getHeaderField("Location"));
                    if(!u.getProtocol().equals("https")||!u.getHost().equals("release-assets.githubusercontent.com")||u.getUserInfo()!=null) throw new IOException("redirect");
                    c.disconnect(); c=connect(u.toString(),"application/octet-stream");
                }
                if(c.getResponseCode()!=200) throw new IOException("download response");
                MessageDigest sha=MessageDigest.getInstance("SHA-256"); long total=0;
                try(InputStream in=c.getInputStream(); OutputStream out=new FileOutputStream(part)) {
                    byte[] buf=new byte[32768]; int n;
                    while((n=in.read(buf))!=-1) { total+=n; if(total>size) throw new IOException("size"); out.write(buf,0,n); sha.update(buf,0,n); percent=(int)(total*100/size); }
                }
                StringBuilder hex=new StringBuilder(); for(byte b:sha.digest()) hex.append(String.format(Locale.ROOT,"%02x",b&255));
                if(total!=size||!hex.toString().equalsIgnoreCase(digest.substring(7))) throw new IOException("checksum");
                if(file().exists()&&!file().delete()) throw new IOException("replace");
                if(!part.renameTo(file())) throw new IOException("save");
                ready=true; state="ready"; message="Обновление скачано и проверено. Подтвердите установку.";
            } finally { c.disconnect(); }
        } catch(Exception e) { state="error"; message="Не удалось скачать обновление. Проверьте интернет и повторите."; }
        finally { part.delete(); }
    }
    void install() {
        if(!ready||!file().isFile()) return;
        if(android.os.Build.VERSION.SDK_INT>=26&&!ctx.getPackageManager().canRequestPackageInstalls()) {
            ctx.startActivity(new Intent(android.provider.Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                Uri.parse("package:"+ctx.getPackageName())).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)); return;
        }
        Intent i=new Intent(Intent.ACTION_VIEW).setDataAndType(Uri.parse("content://"+ctx.getPackageName()+".updates/apk"),"application/vnd.android.package-archive");
        i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK|Intent.FLAG_GRANT_READ_URI_PERMISSION); ctx.startActivity(i);
    }
}
