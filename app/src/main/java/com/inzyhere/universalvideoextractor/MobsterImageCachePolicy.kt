package com.inzyhere.universalvideoextractor

import coil.intercept.Interceptor
import coil.request.CachePolicy
import coil.request.ImageResult
import java.net.URI
import java.util.Locale

/** A shared image loader is not a shared authorization boundary. The default
 * disk cache accepts only vetted public artwork; private native bytes require
 * explicit scoped immutable keys and never enter a public disk cache. */
internal object MobsterImageCachePolicy {
    data class Policy(val memoryAllowed:Boolean,val diskAllowed:Boolean)
    private val signedParameter=Regex("(?i)(?:^|&)(?:x-amz-[^=]+|x-goog-[^=]+|signature|sig|token|access_token|authorization|auth|credential|key|policy|expires|expiry|jwt|sastoken)=")
    fun ownedPublicThumbnail(raw: String, origin: String): Boolean {
        val uri = runCatching { URI(raw) }.getOrNull() ?: return false
        val base = runCatching { URI(origin) }.getOrNull() ?: return false
        if (uri.scheme != "https" || base.scheme != "https" || uri.host.isNullOrBlank() ||
            !uri.host.equals(base.host, ignoreCase = true) ||
            uri.port !in setOf(-1, 443) || base.port !in setOf(-1, 443) ||
            uri.rawUserInfo != null || base.rawUserInfo != null ||
            uri.rawQuery != null || uri.rawFragment != null ||
            !base.rawPath.orEmpty().trim('/').isEmpty() || base.rawQuery != null || base.rawFragment != null) return false
        return Regex("/v1/media/custom-thumbnail/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
            .matches(uri.rawPath.orEmpty())
    }
    fun network(raw:String,hasHeaders:Boolean,scopedKey:String?):Policy? {
        val uri=runCatching { URI(raw) }.getOrNull() ?: return null
        val scheme=uri.scheme?.lowercase(Locale.ROOT)
        if(scheme !in setOf("http","https")) return null
        val scoped=scopedKey?.matches(Regex("mobster-authorized-image:[0-9a-f]{64}"))==true
        val host=uri.host?.lowercase(Locale.ROOT)
        val path=uri.path.orEmpty()
        val sensitive=host.isNullOrBlank() || scheme!="https" || uri.rawUserInfo!=null ||
            uri.port !in setOf(-1,443) || hasHeaders || signedParameter.containsMatchIn(uri.rawQuery.orEmpty()) ||
            path.contains("/private/",ignoreCase=true) || path.startsWith("/v1/community/") ||
            path.startsWith("/v1/me/") || path.startsWith("/v1/moderation/")
        val public= !sensitive && MobsterFeedRestore.publicArtwork(raw).isNotEmpty()
        // Explicit caller DISABLED policies are never promoted by the interceptor.
        return Policy((scoped && scheme=="https" && host!=null && uri.rawUserInfo==null && !hasHeaders && uri.port in setOf(-1,443)) || !sensitive,public)
    }
}

internal class MobsterImageCacheInterceptor:Interceptor {
    override suspend fun intercept(chain:Interceptor.Chain):ImageResult {
        val request=chain.request
        if (MobsterPrivateMedia.isGateway(request.data.toString())) {
            val generation = MobsterSession.sessionGeneration.value
            val authorization = MobsterSession.privateMediaAuthorization(request.data.toString(),generation)
                ?: throw java.io.IOException("Private media sign-in required")
            return chain.proceed(request.newBuilder().addHeader("Authorization",authorization)
                .diskCachePolicy(CachePolicy.DISABLED).memoryCachePolicy(CachePolicy.DISABLED)
                .networkCachePolicy(CachePolicy.DISABLED).build())
        }
        if (MobsterImageCachePolicy.ownedPublicThumbnail(request.data.toString(), BuildConfig.MOBSTER_ACCOUNT_API_URL)) {
            // This endpoint rechecks public eligibility and uses no-store.
            // Request the smaller representation, never cache a revocable URL
            // locally or alter headers sent to unrelated/signed origins.
            val builder = request.newBuilder()
                .diskCachePolicy(CachePolicy.DISABLED).memoryCachePolicy(CachePolicy.DISABLED)
                .networkCachePolicy(CachePolicy.DISABLED)
            if (request.headers["Accept"] == null)
                builder.addHeader("Accept", "image/webp,image/jpeg;q=0.9")
            return chain.proceed(builder.build())
        }
        val policy=MobsterImageCachePolicy.network(request.data.toString(),request.headers.size>0,
            request.memoryCacheKey?.key) ?: return chain.proceed(request)
        val builder=request.newBuilder()
        if(!policy.diskAllowed) builder.diskCachePolicy(CachePolicy.DISABLED)
        if(!policy.memoryAllowed) builder.memoryCachePolicy(CachePolicy.DISABLED)
        return chain.proceed(builder.build())
    }
}
