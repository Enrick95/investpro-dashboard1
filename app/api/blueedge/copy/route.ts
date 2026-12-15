import { authorizeBridge, BridgeError, readBridgeBody } from '@/lib/blueedge/journal-bridge';
import { CopyBeforeIntentError, CopyBridge } from '@/lib/blueedge/copy-bridge';
export const runtime='nodejs';
export const dynamic='force-dynamic';
export const maxDuration=120;
const headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'};
export async function POST(req:Request){
 try{authorizeBridge(req);return Response.json(await new CopyBridge().handle(await readBridgeBody(req)),{headers});}
 catch(error){if(error instanceof CopyBeforeIntentError)return Response.json({code:error.code,error:error.message,beforeIntent:true,memberId:error.memberId,sourceUserId:error.sourceUserId,requestId:error.requestId},{status:409,headers});
  if(error instanceof BridgeError)return Response.json({code:error.code,error:error.message},{status:error.status,headers});
  return Response.json({code:'COPY_UNAVAILABLE',error:'La connexion à la copie est momentanément indisponible.'},{status:503,headers});}
}
