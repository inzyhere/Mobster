package com.inzyhere.universalvideoextractor

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.security.MessageDigest

@Composable
internal fun MobsterRightsClaimsScreen(owner:String,onBack:()->Unit){
    val generation by MobsterSession.sessionGeneration.collectAsState()
    val context=LocalContext.current
    key(owner,generation){
        val scope=rememberCoroutineScope()
        var tab by remember{mutableStateOf("references")}
        var refs by remember{mutableStateOf<List<RightsClaimReference>>(emptyList())}
        var claims by remember{mutableStateOf<List<OwnRightsClaim>>(emptyList())}
        var ref by remember{mutableStateOf<RightsClaimReference?>(null)}
        var candidate by remember{mutableStateOf<RightsClaimCandidate?>(null)}
        var matches by remember{mutableStateOf<List<RightsClaimCandidate>>(emptyList())}
        var cursor by remember{mutableStateOf<String?>(null)}
        var statement by remember{mutableStateOf("")}
        var digest by remember{mutableStateOf("")}
        var attested by remember{mutableStateOf(false)}
        var busy by remember{mutableStateOf(false)}
        var error by remember{mutableStateOf<String?>(null)}
        var message by remember{mutableStateOf<String?>(null)}
        var confirm by remember{mutableStateOf(false)}
        var withdraw by remember{mutableStateOf<OwnRightsClaim?>(null)}
        val currentGeneration=generation
        fun current()=MobsterSession.accountId.value==owner&&MobsterSession.sessionGeneration.value==currentGeneration
        fun clearForm(){candidate=null;statement="";digest="";attested=false;confirm=false}
        fun path(base:String,after:String?)=base+(after?.let{"?after="+RightsClaimModels.id(it)}?:"")
        suspend fun load(after:String?=null){
            if(!current())return
            val chosen=ref
            val base=when{
                tab=="claims"->"/me/rights/claims"
                chosen!=null->"/me/rights/references/"+RightsClaimModels.id(chosen.id)+"/candidates"
                else->"/me/rights/references"
            }
            val result=MobsterSession.authenticated("GET",path(base,after),expectedId=owner,requestGuard={current()})
            if(!current())return
            if(tab=="claims"){
                val p=RightsClaimModels.claims(result);claims=if(after==null)p.items else (claims+p.items).distinctBy{it.id};cursor=p.next?.takeUnless{it==after}
            }else if(chosen!=null){
                val p=RightsClaimModels.candidates(result,chosen);matches=if(after==null)p.items else (matches+p.items).distinctBy{it.id};cursor=p.next?.takeUnless{it==after}
            }else{
                val p=RightsClaimModels.references(result);refs=if(after==null)p.items else (refs+p.items).distinctBy{it.id};cursor=p.next?.takeUnless{it==after}
            }
        }
        fun fail(e:Exception,mutation:Boolean=false){
            if(!current())return
            if(mutation){
                clearForm();withdraw=null;ref=null;matches=emptyList();claims=emptyList();refs=emptyList();cursor=null
                error="The result could not be verified. Refresh before trying again."
                return
            }
            error=when{
                e is AccountError&&e.status==404->"Rights claims or the selected candidate are not currently available."
                e is AccountError&&e.status==429->"Too many requests. Try again later."
                e is AccountError&&e.status in setOf(401,403)->"Sign in again to view your rights claims."
                else->"Could not verify the current rights claim data."
            }
        }
        fun run(operation:suspend()->Unit){
            if(busy||!current())return
            busy=true;error=null
            scope.launch{
                try{operation()}catch(e:CancellationException){throw e}catch(e:Exception){fail(e)}finally{busy=false}
            }
        }
        val picker=rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()){uri->
            if(uri!=null&&current()&&candidate!=null){
                run{
                    val selected=candidate?.id
                    val hash=withContext(Dispatchers.IO){
                        val md=MessageDigest.getInstance("SHA-256")
                        context.contentResolver.openInputStream(uri)?.use{input->
                            val buffer=ByteArray(32*1024);var total=0L
                            try{
                                while(true){
                                    ensureActive();val count=input.read(buffer)
                                    if(count<0)break
                                    total+=count;require(total<=16L*1024*1024)
                                    md.update(buffer,0,count)
                                }
                                require(total>0)
                            }finally{buffer.fill(0)}
                        }?:error("Evidence document unavailable")
                        md.digest().joinToString(""){"%02x".format(it.toInt() and 255)}
                    }
                    if(current()&&candidate?.id==selected)digest=hash
                }
            }
        }
        fun back(){
            if(busy)return
            when{candidate!=null->clearForm();ref!=null->{ref=null;matches=emptyList();clearForm();cursor=null;run{load()}};else->onBack()}
        }
        BackHandler{back()}
        LaunchedEffect(owner,currentGeneration){run{load()}}
        val selectedRef=ref
        val selectedCandidate=candidate
        val submission=if(selectedRef!=null&&selectedCandidate!=null)runCatching{
            RightsClaimModels.submission(selectedRef,selectedCandidate,statement,digest,attested)
        }.getOrNull() else null
        LazyColumn(Modifier.fillMaxSize().imePadding().padding(horizontal=MobsterSpacing.md),verticalArrangement=Arrangement.spacedBy(12.dp)){
            item{
                MobsterV3SocialHeader("Rights claims",{back()},trailing={
                    TextButton(enabled=!busy,onClick={clearForm();withdraw=null;error=null;message=null;run{load()}}){Text("Refresh")}
                })
                Text("Only approved Mobster upload references. An identical-file candidate is not proof of infringement. Submitting a claim does not remove or restrict content.")
                Row(horizontalArrangement=Arrangement.spacedBy(8.dp)){
                    FilterChip(selected=tab=="references",enabled=!busy,onClick={tab="references";ref=null;clearForm();message=null;cursor=null;run{load()}},label={Text("My references")})
                    FilterChip(selected=tab=="claims",enabled=!busy,onClick={tab="claims";ref=null;clearForm();message=null;cursor=null;run{load()}},label={Text("My claims")})
                }
                if(busy)LinearProgressIndicator(Modifier.fillMaxWidth())
                error?.let{Text(it,color=MaterialTheme.colorScheme.error)}
                message?.let{Text(it)}
            }
            if(tab=="claims"){
                if(!busy&&claims.isEmpty())item{Text("No current claims.")}
                items(claims,key={it.id}){claim->
                    OutlinedCard(Modifier.fillMaxWidth()){
                        Column(Modifier.padding(12.dp),verticalArrangement=Arrangement.spacedBy(4.dp)){
                            Text(claim.state.replaceFirstChar{it.uppercase()},style=MaterialTheme.typography.titleMedium)
                            Text("Candidate "+claim.candidateId)
                            Text("Claim only · expires "+claim.expiresAt.take(10))
                            Text("Review: "+claim.reviewState.replace('_',' '))
                            claim.reviewReason?.let{Text(it.replace('_',' '),style=MaterialTheme.typography.bodySmall)}
                            if(claim.state=="submitted")TextButton(enabled=!busy,onClick={withdraw=claim}){Text("Withdraw claim")}
                        }
                    }
                }
            }else if(selectedCandidate!=null&&selectedRef!=null){
                item{
                    Text(selectedCandidate.title.ifBlank{"Selected candidate"},style=MaterialTheme.typography.titleLarge)
                    Text("Reference scope: "+selectedRef.territory+" · "+selectedRef.basis)
                    Text("Explain why your current accepted rights may conflict with the candidate. Do not enter credentials, addresses, phone numbers or unrelated personal details.")
                    OutlinedTextField(value=statement,onValueChange={if(it.length<=1000)statement=it},label={Text("Claim statement")},modifier=Modifier.fillMaxWidth(),minLines=3,maxLines=6,enabled=!busy)
                    OutlinedButton(enabled=!busy,onClick={picker.launch(arrayOf("application/pdf","text/plain","image/*"))},modifier=Modifier.fillMaxWidth()){Text("Calculate evidence document SHA-256")}
                    Text("The selected document stays on your device. Only its digest and your statement are submitted; the digest itself is not verified proof.",style=MaterialTheme.typography.bodySmall)
                    OutlinedTextField(value=digest,onValueChange={if(it.length<=64&&it.all{c->c in '0'..'9'||c in 'a'..'f'})digest=it},label={Text("Evidence SHA-256")},modifier=Modifier.fillMaxWidth(),singleLine=true,enabled=!busy)
                    Row(verticalAlignment=androidx.compose.ui.Alignment.CenterVertically){
                        Checkbox(checked=attested,onCheckedChange={attested=it},enabled=!busy)
                        Text("I assert that this claim concerns the approved reference and I am authorized to submit the stated evidence.")
                    }
                    Button(enabled=!busy&&submission!=null,onClick={confirm=true},modifier=Modifier.fillMaxWidth()){Text("Submit claim for review")}
                }
            }else if(selectedRef!=null){
                item{Text("Exact verified-file candidates · "+selectedRef.territory,style=MaterialTheme.typography.titleMedium)}
                if(!busy&&matches.isEmpty())item{Text("No current public candidates in this scope.")}
                items(matches,key={it.id}){match->
                    OutlinedCard(Modifier.fillMaxWidth()){
                        Column(Modifier.padding(12.dp)){
                            Text(match.title.ifBlank{"Candidate"},style=MaterialTheme.typography.titleMedium)
                            Text(match.mediaType+" · exact candidate only")
                            TextButton(enabled=!busy,onClick={clearForm();candidate=match;message=null}){Text("Prepare claim")}
                        }
                    }
                }
            }else{
                if(!busy&&refs.isEmpty())item{Text("No current approved first-party references.")}
                items(refs,key={it.id}){reference->
                    OutlinedCard(Modifier.fillMaxWidth()){
                        Column(Modifier.padding(12.dp)){
                            Text(reference.territory+" · "+reference.basis,style=MaterialTheme.typography.titleMedium)
                            Text("Valid until "+reference.validUntil)
                            TextButton(enabled=!busy,onClick={ref=reference;matches=emptyList();cursor=null;clearForm();message=null;run{load()}}){Text("View exact candidates")}
                        }
                    }
                }
            }
            if(cursor!=null&&selectedCandidate==null)item{
                OutlinedButton(enabled=!busy,onClick={val after=cursor;run{load(after)}},modifier=Modifier.fillMaxWidth()){Text("Load more")}
            }
        }
        if(confirm&&submission!=null)AlertDialog(onDismissRequest={confirm=false},title={Text("Submit this claim?")},
            text={Text("This creates a bounded claim record for human review. It does not establish infringement or remove the candidate. You can withdraw the claim.")},
            dismissButton={TextButton(onClick={confirm=false}){Text("Cancel")}},
            confirmButton={Button(enabled=!busy,onClick={
                confirm=false
                val request=submission
                run{
                    try{
                        val result=RightsClaimModels.claim(MobsterSession.authenticated("POST","/me/rights/claims",request,expectedId=owner,requestGuard={current()}))
                        require(result.referenceId==selectedRef?.id&&result.candidateId==selectedCandidate?.id&&result.state=="submitted")
                        if(current()){clearForm();ref=null;tab="claims";cursor=null;load();message="Claim submitted. No content action was taken."}
                    }catch(e:CancellationException){throw e}catch(e:Exception){fail(e,true)}
                }
            }){Text("Submit")}})
        withdraw?.let{claim->AlertDialog(onDismissRequest={withdraw=null},title={Text("Withdraw claim?")},
            text={Text("This withdraws your evidence claim. It does not automatically change any separate moderation decision.")},
            dismissButton={TextButton(onClick={withdraw=null}){Text("Cancel")}},
            confirmButton={Button(enabled=!busy,onClick={
                withdraw=null
                run{
                    try{
                        val result=RightsClaimModels.claim(MobsterSession.authenticated("POST","/me/rights/claims/"+RightsClaimModels.id(claim.id)+"/withdraw",
                            JSONObject().put("expectedRevision",claim.revision),expectedId=owner,requestGuard={current()}))
                        require(result.id==claim.id&&result.revision==claim.revision+1&&result.state=="withdrawn")
                        if(current()){load();message="Claim withdrawn."}
                    }catch(e:CancellationException){throw e}catch(e:Exception){fail(e,true)}
                }
            }){Text("Withdraw")}})}
    }
}
