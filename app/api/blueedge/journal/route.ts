import { authorizeBridge, BridgeError, JournalBridge, readBridgeBody } from '@/lib/blueedge/journal-bridge';

export const runtime='nodejs';
export const dynamic='force-dynamic';
export const maxDuration=60;
const headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'};

export async function POST(req:Request) {
  try {
    authorizeBridge(req);
    const result=await new JournalBridge().handle(await readBridgeBody(req));
    return Response.json(result,{headers});
  } catch(error) {
    // Never log/serialize upstream errors, credential bodies or encrypted jobs.
    if(error instanceof BridgeError)return Response.json({code:error.code,error:error.message},{status:error.status,headers});
    return Response.json({code:'BRIDGE_UNAVAILABLE',error:'La synchronisation est momentanément indisponible.'},{status:503,headers});
  }
}
