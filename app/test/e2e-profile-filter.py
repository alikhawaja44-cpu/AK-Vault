from playwright.sync_api import sync_playwright
errs=[]
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome'); pg=b.new_page(viewport={'width':390,'height':844})
    pg.on('pageerror',lambda e:errs.append(str(e)))
    pg.goto('http://localhost:5199/'); pg.wait_for_timeout(1200)
    for k in '1234': pg.click(f'.pad button:text-is("{k}")')
    pg.wait_for_timeout(800); pg.click('.nav button:has-text("History")'); pg.wait_for_timeout(400)
    n0=pg.locator('.item').count(); pg.select_option('select[aria-label=Profile]','me'); pg.wait_for_timeout(300)
    print('items', n0, '->', pg.locator('.item').count())
    b.close()
print('ERRORS:',errs)
