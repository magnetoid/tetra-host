const ROLE: Record<string, string> = { owner: "Owner", admin: "Admin", member: "Member", platform_admin: "Platform staff" }

export const roleOf = (role: string) => ROLE[role] ?? role
