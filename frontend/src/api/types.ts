export interface Paginated<T> {
  count: number
  next: string | null
  previous: string | null
  results: T[]
}

export interface Competition {
  id: number
  name: string
  code: string
  country: string
  country_code: string
  country_flag: string | null
  logo_url: string | null
  current_season: number | null
}
