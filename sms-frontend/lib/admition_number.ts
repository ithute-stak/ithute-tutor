import api from "@/lib/axios-setup"

export async function reserveAdmissionNumber(school:string, signal:AbortSignal) {
    const {data} = await api.post<{admission_number:string}>(
        "/api/students/reserve-admission-number", {},
        {headers:{"X-School-ID":school}, signal}
    )
    return data.admission_number
}
