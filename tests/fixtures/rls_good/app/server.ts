import { createClient } from '@supabase/supabase-js'
// service_role only on the server (route handler), key name does not start with NEXT_PUBLIC_
export const admin = createClient(process.env.SUPABASE_URL!, process.env.SUPABASE_SECRET_KEY!)
