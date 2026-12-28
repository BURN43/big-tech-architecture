import { createClient } from '@supabase/supabase-js'
// Bug: service_role key in browser code
export const supabase = createClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_SERVICE_ROLE_KEY!)
